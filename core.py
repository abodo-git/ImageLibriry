"""منطق مكتبة الصور: فهرس SQLite، فحص مجلد Data، البيانات الوصفية، والصور المصغرة.

الفهرس (``library.db``) هو المصدر الوحيد للبيانات الوصفية: الاسم، التاريخ،
مسار المصغرة، منطقة القص، مجموعات التكرار، وبصمة المحتوى.

ملف ``library.json`` القديم يُقرأ مرة واحدة فقط عند الترقية:
- تُنسخ منه نسخة إلى ``backups/`` قبل أي شيء.
- تُستورد بياناته إلى الفهرس.
- يُعاد تسميته إلى ``library.json.migrated`` حتى لا يُقرأ مرة أخرى.
وإذا كان تالفاً يُنقل إلى ``library.json.corrupt-<طابع زمني>`` ويبدأ الفهرس
فارغاً مع تسجيل ذلك في جدول meta، بدل أن يُكتب فوقه.

أمان البيانات:
- إذا كان مجلد Data غير موجود أو غير قابل للقراءة فلا يُحذف أي سجل ولا
  يُعلَّم أي سجل كمفقود: يُعاد 0 وتصبح ``data_available`` مساوية False.
- الملفات التي اختفت من Data تُعلَّم ``status='missing'`` وتبقى بياناتها
  الوصفية (الاسم والتاريخ والقص ومجموعة التكرار) محفوظة حتى يعيد المستخدم
  الملف أو يتخلى عنه صراحةً عبر ``forget``.

قاعدة التاريخ: التاريخ يُقرأ من اسم الملف مرة واحدة عند الإدخال، وبعدها
التاريخ المحفوظ هو المرجع ولا يغيّره الفحص أبداً، حتى لو أُعيد تسمية الملف.
من يريد إعادة القراءة من الاسم يستخدم ``reread_date`` صراحةً.

التحميل الكسول: ``Library.__init__`` لا يبني كائنات الصور كلها. ``entries``
خريطة تقرأ الصف من الفهرس عند أول طلب، والشبكة تقرأ صفحة واحدة عبر
``query_page``. ولهذا يبدأ التطبيق بسرعة حتى مع عشرات آلاف الصور.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import importlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, NamedTuple, cast

from PIL import Image, ImageOps

import version

try:  # سلة محذوفات النظام إن كانت الحزمة مثبّتة
    from send2trash import send2trash as _send2trash
except Exception:  # pragma: no cover - يعتمد على البيئة
    _send2trash = None

# هل يُرسل الحذف النهائي إلى سلة محذوفات النظام؟
RECYCLE_AVAILABLE = _send2trash is not None

# قفل الملف: واجهتان مختلفتان تماماً. الفصل هنا مرة واحدة بـ sys.platform
# لأن mypy يحلّل فرع المنصة التي يعمل عليها فقط، فيبقى نظيفاً على ويندوز
# ولينكس معاً بدل أن يمرّ على لينكس ويُخفي عطلاً على ويندوز.
if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def _app_dir() -> Path:
    """مجلد البرنامج: مجلد الملف المصدر، أو مجلد الـ exe بعد التجميد.

    داخل exe مجمّع بـ PyInstaller يكون ``__file__`` في مجلد مؤقت يُحذف عند
    الإغلاق، فلو بُني المسار منه لضاعت Data والفهرس مع كل تشغيل.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _app_dir()

SETTINGS_APP_NAME = "ImageLibriry"
# نسخة البرنامج من مصدرها الواحد (version.py) لا رقم مكتوب بيد هنا.
APP_VERSION = version.VERSION

def settings_file() -> Path:
    """ملف إعدادات المستخدم، خارج المكتبة عمداً.

    لو كُتب الاختيار داخل المكتبة لاختفى مع المجلد الذي يصفه: يضيع العنوان في
    اللحظة التي ينقل فيها المستخدم مجلده أو ينفصل قرص خارجي، فيعود البرنامج
    إلى مجلد البرنامج ويظن أن المكتبة مفقودة. لذلك يُحفظ في مجلد إعدادات
    النظام: ``%APPDATA%\\ImageLibriry`` على ويندوز، و``~/.config/imagelibiry``
    على لينكس (أو ``XDG_CONFIG_HOME`` إن كان مضبوطاً).
    """
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
    else:
        base = os.environ.get("XDG_CONFIG_HOME")
        root = Path(base) if base else Path.home() / ".config"
    return root / SETTINGS_APP_NAME / "settings.json"


def _read_settings(file: Path) -> dict:
    """محتوى ملف الإعدادات كقاموس، أو قاموس فارغ إن كان تالفاً أو غائباً.

    إعداد تالف لا يجوز أن يصير عطلاً يمنع فتح البرنامج.
    """
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_setting(key: str, default: object = None, *, path: Path | None = None) -> object:
    """إعداد واحد من ملف الإعدادات، أو القيمة الافتراضية إن غاب."""
    file = Path(path) if path is not None else settings_file()
    return _read_settings(file).get(key, default)


def save_setting(key: str, value: object, *, path: Path | None = None) -> Path:
    """يحفظ إعداداً واحداً ويُبقي غيره: كتابة مفتاح لا تمحو إعداداً آخر.

    كتابة الملف كله بمفتاح واحد كانت تمحو ما ليس في تلك الكتابة، فأي إعداد
    جديد يمحو جاره.
    """
    file = Path(path) if path is not None else settings_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    payload = _read_settings(file)
    payload[key] = value
    file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return file


def _dimension(value: object) -> int | None:
    """رقم صالح من قيمة قد تكون نصاً أو شيئاً آخر تماماً."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        # قيمة الإعداد ليست رقماً: تُقرأ كأنها غائبة، فيُستعمل الافتراضي.
        return None


WINDOW_DEFAULT = (1200, 850)
WINDOW_MIN = (920, 640)
WINDOW_MAX = (8000, 8000)


def window_size(*, path: Path | None = None) -> tuple[int, int]:
    """مقاس النافذة المحفوظ، أو الافتراضي إن لم يوجد صالح.

    كان المقاس ثابتاً في الشيفرة، فالنافذة تفتح دائماً 1200x850 مهما كبّرها
    المستخدم أو صغّرها: مقاس يكفي شاشة ويضيق على أخرى. المقاس الآن يُقرأ من
    الإعدادات ويُحفظ عند الإغلاق، وما ليس زوجاً سليماً يعود إلى الافتراضي
    بدل أن يفتح نافذة بحجم صفر.
    """
    saved = load_setting("window_size", None, path=path)
    if not isinstance(saved, (list, tuple)) or len(saved) != 2:
        return WINDOW_DEFAULT
    width, height = _dimension(saved[0]), _dimension(saved[1])
    if width is None or height is None:
        return WINDOW_DEFAULT
    if width < WINDOW_MIN[0] or height < WINDOW_MIN[1]:
        return WINDOW_DEFAULT
    return (min(width, WINDOW_MAX[0]), min(height, WINDOW_MAX[1]))


def save_window_size(width: object, height: object, *, path: Path | None = None) -> None:
    """يحفظ مقاس النافذة. لا يرفع: مقاس لا يُحفظ ليس سبباً لإسقاط برنامج."""
    pair = (_dimension(width), _dimension(height))
    if pair[0] is None or pair[1] is None:
        return
    if pair[0] < WINDOW_MIN[0] or pair[1] < WINDOW_MIN[1]:
        return
    # المقاس تفضيل: فشل حفظه لا يُسقط برنامجاً، وهو شرط الدالة المكتوب أعلاه.
    with contextlib.suppress(Exception):
        save_setting("window_size", list(pair), path=path)


def load_library_root(
    default: Path, *, path: Path | None = None, problems: list[str] | None = None
) -> Path:
    """يقرأ مجلد المكتبة المحفوظ، أو الافتراضي إن لم يوجد إعداد صالح.

    أي خطأ في الملف (JSON تالف، قيمة غير نصية) يعود إلى الافتراضي بدل أن يمنع
    الإقلاع: إعداد تالف لا يجوز أن يصير عطلاً يمنع فتح البرنامج.

    ``problems`` يستقبل سبب العودة إلى الافتراضي حين يكون السبب عطلاً لا غياباً:
    ملف تالف يعني أن مجلد المكتبة المحفوظ لم يُقرأ، وأن ما يُعرض الآن مكتبة
    أخرى. والعودة الصامتة تجعل صاحب المكتبة يرى مكتبة غير مكتبته ولا يعرف
    لماذا — والفرق بين «لا ملف إعداد بعد» و«ملف لا يُقرأ» هو الفرق بين أول
    تشغيل وعطل.
    """
    file = Path(path) if path is not None else settings_file()
    try:
        raw = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        # أول تشغيل: لا ملف، ولا كلام. الافتراضي هو الصواب لا نتيجة عطل.
        return Path(default)
    except OSError as error:
        if problems is not None:
            problems.append(
                f"تعذّرت قراءة ملف الإعدادات {file.name}: {describe_io_error(error)}،"
                " فلم يُقرأ مجلد مكتبتك، وتُعرض الآن مكتبة مجلد البرنامج."
                " اختر مجلدك من الإعدادات."
            )
        return Path(default)
    try:
        data = json.loads(raw)
    except ValueError:
        if problems is not None:
            problems.append(
                f"ملف الإعدادات {file.name} غير صالح، فلم يُقرأ مجلد مكتبتك،"
                " وتُعرض الآن مكتبة مجلد البرنامج. اختر مجلدك من الإعدادات."
            )
        return Path(default)
    value = data.get("library_root") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        if problems is not None:
            problems.append(
                f"ملف الإعدادات {file.name} لا يحمل مسار مكتبة صالحاً،"
                " وتُعرض الآن مكتبة مجلد البرنامج. اختر مجلدك من الإعدادات."
            )
        return Path(default)
    return Path(value)


def save_library_root(root: Path, *, path: Path | None = None) -> Path:
    """يحفظ مجلد المكتبة ويعيد مسار الملف الذي كُتب فيه."""
    return save_setting("library_root", str(Path(root)), path=path)


def resolve_library_root(picked: Path) -> Path:
    """يحوّل المجلد الذي اختاره المستخدم إلى جذر مكتبة.

    ثلاث حالات حقيقية: مجلد مكتبة قائم (فيه Data أو library.db)، أو مجلد Data
    نفسه (اختيار بديهي لأن الرسالة تتكلم عن Data)، أو مجلد جديد تُنشأ تحته
    Data. الأول والثاني لا يغيّران شيئاً على القرص؛ الثالث لا ينشئ شيئاً حتى
    يضغط المستخدم زر الإنشاء.
    """
    picked = Path(picked)
    if (picked / "Data").is_dir() or (picked / "library.db").is_file():
        return picked
    if picked.name.lower() == "data" and picked.parent != picked:
        return picked.parent
    return picked


SCHEMA_VERSION = 1

# امتدادات الصور المدعومة
IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
}

# صيغ صور لا يقرأها البرنامج بعد: تُعدّ وتُسمّى في نتيجة الاستيراد بدل أن
# تُسقط بصمت. مجلد من صور iPhone بصيغة HEIC كان يقول "لم تُضف صور" بلا سبب.
UNSUPPORTED_PHOTO_EXTENSIONS = {
    ".heic",
    ".heif",
    ".avif",
    ".jxl",
    ".dng",
    ".cr2",
    ".cr3",
    ".nef",
    ".arw",
    ".orf",
    ".rw2",
    ".raf",
    ".psd",
    ".svg",
    ".ico",
    ".tga",
    ".jp2",
}


def count_images_in(folder: Path, limit: int = 200_000) -> int:
    """كم صورة يقرأها البرنامج داخل مجلد، بلا فهرس وبلا نسخ.

    حين يختار المستخدم مجلداً فيه صوره بالفعل، الرقم هو ما يفرّق بين "مجلد
    فارغ" و"مجلد فيه 1200 صورة وData غير موجود": الحالتان تُعرضان الآن
    بالكلمة نفسها، والثانية ليست خطأ المستخدم.
    """
    total = 0
    try:
        for path in Path(folder).rglob("*"):
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                total += 1
                if total >= limit:
                    break
    except OSError:
        return total
    return total


def _looks_like_photo(suffix: str) -> bool:
    """صيغة صورة نعرفها ولا نقرأها، لا ملفاً ليس صورة."""
    return suffix.lower() in UNSUPPORTED_PHOTO_EXTENSIONS


# صور iPhone بصيغة HEIC هي الافتراضية على الجهاز، وPillow لا يقرأها وحدها.
# المكتبة pillow-heif تضيف القارئ؛ تُستعمل إن كانت مثبّتة، وإن لم تكن تُعدّ
# الصيغة وتُسمّى في نتيجة الاستيراد بدل أن يقول المجلد "لم تُضف صور" بلا سبب.
HEIF_EXTENSIONS = {".heic", ".heif"}


def _register_heif() -> bool:
    """يصل قارئ HEIC بـ Pillow إن كان مثبّتاً. الفشل يعني: الصيغة تُسمّى ولا تُقرأ."""
    try:
        import pillow_heif  # noqa: PLC0415 - اختياري، ولا يجوز أن يُسقط البرنامج
    except Exception:
        return False
    try:
        pillow_heif.register_heif_opener()
    except Exception:
        return False
    return True


HEIF_SUPPORTED = _register_heif()
if HEIF_SUPPORTED:
    IMAGE_EXTENSIONS |= HEIF_EXTENSIONS

# أسماء الأشهر بالإنجليزية كما هي مستخدمة في مجلدات Data (مثال: 07-Dec-2026)
_MONTH_NAMES = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

# يطابق: 2026-12-07_022624 أو 2026-12-07 02-26-24 أو 2026-12-07
_TIMESTAMP_RE = re.compile(
    r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"(?:[ _T](?P<hour>\d{2})[-_.:]?(?P<minute>\d{2})[-_.:]?(?P<second>\d{2}))?"
)

_LRM = "\u200e"  # علامة اتجاه من اليسار لليمين لعرض التواريخ داخل واجهة عربية

# بصمة المحتوى تقرأ أول 128 كيلوبايت فقط. الملفات المتطابقة تتشارك الحجم
# والبداية، وهذا يكفي لاقتراح المكررات؛ ولا يُحذف شيء أبداً على بصمة جزئية:
# الحذف كمكرر يتطلب بصمة كاملة (``full_hash``) أولاً.
HASH_SAMPLE = 128 * 1024

# مقاسات المصغرات: واحدة تُعرض في التفاصيل والقص، وأصغر للبطاقات في الشبكة.
# بطاقة واحدة لا تحتاج صورة بعرض 600 بكسل، وشبكة من 120 بطاقة تستهلك ذاكرة
# أكبر بذلك الفرق.
THUMB_SIZE = 600
CARD_SIZE = 320
# المصغرة الكاملة: النسبة كما في الصورة بلا قصّ إلى مربع. أصغر من المربعة
# لأنها ملف ثانٍ لكل صورة: 480 بكسل ونسبة 0.8 تعطي نحو 40 كيلوبايت.
FIT_SIZE = 480
FIT_QUALITY = 80
# المعاينة تُعرض على الشاشة فقط: PNG كان يضاعف حجمها ثلاث مرات على صور
# حقيقية، وJPEG عند 88 لا يُظهر فرقاً محسوساً عند هذا المقاس (قياس:
# 47 dB عند 1600، و50 dB عند مقاس العرض).
PREVIEW_SIZE = 1600
PREVIEW_QUALITY = 88

_SCHEMA_TABLES = """

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    rel_path     TEXT PRIMARY KEY,
    folder       TEXT NOT NULL DEFAULT '',
    name         TEXT NOT NULL,
    date         TEXT NOT NULL,
    thumb        TEXT,
    card         TEXT,
    -- بصمة الإعدادات التي بُنيت بها المصغرة. كاتبها الوحيد بانِي المصغرة
    -- (ensure_thumbnail وmake_thumbnail عبر _record_thumb_stamp)؛ لا يكتبها
    -- نقل ولا إعادة تسمية ولا فحص، وإلا صار المخزَّن والحالي شيئاً واحداً
    -- وصار الفحص يقارن الصفّ بنفسه وينجح دائماً. NULL تعني «لم تُقس».
    thumb_stamp  TEXT,
    crop         TEXT,
    rotate       INTEGER NOT NULL DEFAULT 0,
    angle        REAL NOT NULL DEFAULT 0,
    content_hash TEXT,
    trash_path   TEXT,
    size         INTEGER NOT NULL DEFAULT 0,
    mtime        REAL NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ok',
    time_known   INTEGER NOT NULL DEFAULT 1,
    -- من أين جاء التاريخ: 'name' أو 'exif' أو 'mtime'. NULL في صفّ قديم لا
    -- نعرف مصدره، فلا يُقال عنه شيء بدل أن يُدَّعى.
    date_source  TEXT,
    added_at     TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS thumb_failures (
    rel_path TEXT PRIMARY KEY,
    error    TEXT NOT NULL,
    at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS colour_failures (
    rel_path TEXT PRIMARY KEY,
    error    TEXT NOT NULL,
    at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS duplicate_groups (
    id INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS duplicate_members (
    group_id INTEGER NOT NULL REFERENCES duplicate_groups(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    -- حالة الملف الرخيصة لحظة الإعلان: الحجم ووقت التعديل. بها يُقاس في
    -- الشريط «هل هذه المجموعة ما زالت كما أُعلنت» بلا قراءة بايت واحد،
    -- والبصمة الكاملة تبقى للحظة التي يُقرَّر فيها الحذف. NULL في مجموعة
    -- ورثت من نسخة أقدم: تُختم عند أول إقلاع، ولا يُدّعى عنها شيء قبله.
    size     INTEGER,
    mtime    REAL,
    PRIMARY KEY (group_id, rel_path)
);

-- نيّة نقل إلى السلة، تُكتب قبل نقل الملف وتُحذف بعد تحديث صفّه. الانقطاع
-- بينهما يترك ملفاً في السلة وصفّاً في المكتبة يقول «موجودة»: لا يراه صاحبه
-- في السلة ولا يجده في المكتبة، فتُقرأ هذه النيّة عند الإقلاع ويُنهى النقل.
CREATE TABLE IF NOT EXISTS trash_intents (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    name     TEXT NOT NULL,
    from_rel TEXT NOT NULL,
    to_path  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS destructive_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    name     TEXT NOT NULL,
    -- مسار الصورة في المكتبة لحظة خروجها، لا مكان ملفها في السلة: قارئ السجلّ
    -- بعد أسبوع يعرف المسار الذي كان يراه في مكتبته (قرار 83).
    rel_path TEXT NOT NULL,
    action   TEXT NOT NULL DEFAULT 'purge',
    seen     INTEGER NOT NULL DEFAULT 0,
    -- ومكان الملف لحظة الخروج، لأنه حقيقة أخرى: بها يُعرف أين ذهب الملف،
    -- ومنها يُستأنف حذف انقطع.
    trash_path TEXT,
    -- 'library' للصفوف التي كُتبت بعد القرار 83. وNULL للصفوف الأقدم: كُتب
    -- فيها مسار السلة حين مرّت الصورة بالسلة، ولا تُعاد كتابتها لأن التخمين
    -- في سجلّ حذف أسوأ من الاعتراف بالجهل. القارئ يقول ذلك بدل أن يدّعي.
    path_kind  TEXT
);

"""
# الفهارس والمشغّلات منفصلة عن الجداول: فهرس على عمود تُضيفه الترقية
# (مثل folder) لا يُنشأ في قاعدة قديمة قبل أن تُضيفه. تُنفَّذ بعد
# _ensure_columns، وقبلها لا.
_SCHEMA_REST = """
CREATE INDEX IF NOT EXISTS idx_items_status_date ON items(status, date);
CREATE INDEX IF NOT EXISTS idx_items_folder ON items(folder);
-- تغطية: GROUP BY folder مع شرط الحالة يُقرأ من الفهرس وحده
CREATE INDEX IF NOT EXISTS idx_items_status_folder ON items(status, folder);
CREATE INDEX IF NOT EXISTS idx_items_hash ON items(content_hash);
CREATE INDEX IF NOT EXISTS idx_items_thumb ON items(status, thumb);
CREATE INDEX IF NOT EXISTS idx_members_rel ON duplicate_members(rel_path);
"""
# النصّ الكامل كما يُقرأ في مكان واحد (والاختبارات تبني مخطّطاً قديماً منه).
# التنفيذ لا يستعمله: _prepare ينفّذ الجداول، ثم يضيف الأعمدة الناقصة،
# ثم الفهارس - وإلا فشل إنشاء فهرس على عمود لم تُضفه الترقية بعد.
_SCHEMA = _SCHEMA_TABLES + _SCHEMA_REST

# فهرس البحث النصي: trigram على الاسم والمسار والتاريخ.
#
# البحث بلا فهرس مقارنة جزئية على كل صف، أي مسح كامل عند كل كلمة. الـtrigram
# يفهرس كل ثلاثة محارف متجاورة، فيخدم البحث الجزئي نفسه من الفهرس (قياس على
# 100 ألف صورة: صفحة بحث من 80 مللي ثانية إلى 8، والعدّ من 173 إلى 7).
#
# الكلمة الأقصر من ثلاثة محارف لا يخدمها الفهرس إطلاقاً، فتبقى هي والاستعلام
# الذي يحتويها على المسار القديم كاملاً؛ الخلط بين الاثنين أبطأ من المسح وحده
# (قياس: 237 مللي ثانية مقابل 167).
#
# الجدول محتواه من items (content='items')، فبناؤه مرة واحدة قراءة من الجدول
# لا نسخة ثانية من النصوص، وتحديث صف يُعيد فهرسته. الفهرس لا يُنشأ إلا إذا
# كان SQLite يدعمه: قاعدة أقدم تفتح المكتبة وتعمل بالمسار القديم بلا فشل.
_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    name, rel_path, date,
    content='items', content_rowid='rowid',
    tokenize='trigram'
);
-- المشغّلات تُسقط وتُعاد في كل فتح: نسخة قديمة منها تفهرس عمود التاريخ الخام،
-- فتبقى أجزاء الثانية قابلة للبحث («799» يطابق كل صورة) مهما أُصلح البناء.
DROP TRIGGER IF EXISTS items_fts_insert;
DROP TRIGGER IF EXISTS items_fts_update;
DROP TRIGGER IF EXISTS items_fts_delete;
CREATE TRIGGER items_fts_insert AFTER INSERT ON items BEGIN
    INSERT INTO items_fts(rowid, name, rel_path, date)
    VALUES (new.rowid, new.name, new.rel_path, substr(new.date, 1, 16));
END;
-- الفهرسة تُعاد فقط عندما يتغيّر نص مفهرس: تحديث المصغّرة أو الحالة لا يمسّها.
CREATE TRIGGER items_fts_update
AFTER UPDATE OF name, rel_path, date ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, name, rel_path, date)
    VALUES ('delete', old.rowid, old.name, old.rel_path, substr(old.date, 1, 16));
    INSERT INTO items_fts(rowid, name, rel_path, date)
    VALUES (new.rowid, new.name, new.rel_path, substr(new.date, 1, 16));
END;
CREATE TRIGGER items_fts_delete AFTER DELETE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, name, rel_path, date)
    VALUES ('delete', old.rowid, old.name, old.rel_path, substr(old.date, 1, 16));
END;
"""

# مفتاح meta الذي يقول إن الفهرس بُني كاملاً. غيابه يعني بناءً لم يكتمل،
# والبحث يعمل بالمسار القديم حتى يكتمل.
# مفتاح نسخة الفهرس: تغيير ما يُفهرس (هنا: التاريخ المقتطع إلى الدقيقة بدل
# الخام) يجعل النسخة القديمة «غير جاهزة»، فيُبنى الفهرس مرة واحدة. و«قيد
# البناء» علامة تُكتب قبل العمل وتُستبدل عند إتمامه، فإن انقطع البرنامج في
# منتصفه وجدت الإقلاع التالي علامةً ناقصة فأعادت البناء ولم تتركه نصفاً.
_SEARCH_META = "search_index"
_SEARCH_READY = "ready2"
_SEARCH_BUILDING = "building"
# أقصى عدد مسارات في استعلام IN واحد (حدّ SQLite أقل من هذا، والدفعات تكفيه).
_IN_CHUNK = 500


# ---------------------------------------------------------------------------
# دوال مساعدة
# ---------------------------------------------------------------------------


def has_time_of_day(value: str) -> bool:
    """هل في النص ساعة مكتوبة؟ "2026-05-01" بلا ساعة، و"2026-05-01 14:30" بها."""
    return bool(re.search(r"\d{1,2}[:.]\d{2}", value))


def parse_timestamp_parts(value: str) -> tuple[datetime, bool] | None:
    """التاريخ، وهل كان في النص وقت فعلي، أو None إن لم يكن فيه تاريخ.

    الاسم قد يحمل تاريخاً بلا وقت. إكمال الوقت بأصفار يجعل "منتصف الليل"
    و"وقت مجهول" شيئاً واحداً، فيُعرض 00:00 على صورة لا نعرف ساعتها.
    """
    match = _TIMESTAMP_RE.search(value)
    if not match:
        return None
    try:
        parsed = datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            int(match.group("hour") or 0),
            int(match.group("minute") or 0),
            int(match.group("second") or 0),
        )
    except ValueError:
        # الاسم لا يطابق صيغة التاريخ: يُترك لمن يجرّب الصيغ التالية.
        return None
    return (parsed, match.group("hour") is not None)


_TYPED_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def parse_date_input(value: str) -> tuple[datetime, bool] | None:
    """تاريخ كتبه صاحب الصورة بيده، وهل كتب معه ساعة.

    وليس ``parse_timestamp_parts``: تلك تقرأ أسماء الملفات، وقواعدها قواعد
    اسم - تحتاج الثواني، وتقبل الفواصل التي تكتبها الكاميرات. ومن يكتب
    تاريخاً في حقل يقصد «2019-03-04» أو «2019-03-04 17:45»، ولا شيء آخر.
    فقاعدتان لقارئين مختلفين، ولكل واحدة اختبارها.

    والثواني لا تُضاف من عندنا: من كتب ساعة بلا ثوانٍ فساعته معروفة ودقيقته
    معروفة، ومن كتب تاريخاً وحده فساعته مجهولة - وهذا الفرق هو ما يُعرض.
    """
    text = value.strip()
    for shape in _TYPED_DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, shape)
        except ValueError:
            continue
        return (parsed, "%H" in shape)
    return None


def exif_taken_at(path: Path) -> datetime | None:
    """وقت التصوير كما تقوله الصورة عن نفسها، أو None.

    الأسماء التي لا تحمل تاريخاً كانت تُؤرَّخ بتاريخ تعديل الملف، وهو تاريخ
    النسخ لا التصوير: صورة من 2019 نُسخت اليوم تُؤرَّخ اليوم وتُعرض كأنها
    جديدة. وEXIF هو ما تعرفه الصورة عن لحظة التقاطها، فيُقرأ قبل التخمين.
    """
    tags = (36867, 36868, 306)  # DateTimeOriginal، DateTimeDigitized، DateTime
    try:
        with open_photo(path) as handle, Image.open(handle) as image:
            exif = image.getexif()
            for tag in tags:
                raw = exif.get(tag)
                if not raw:
                    with contextlib.suppress(Exception):
                        raw = exif.get_ifd(0x8769).get(tag)
                if not raw:
                    continue
                text = str(raw).strip()
                for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                    # صيغة EXIF بالفواصل المنقّطة، وبعض الكاميرات تكتبها
                    # بالشرطات؛ كلتاهما تُقرأ.
                    try:
                        return datetime.strptime(text, fmt)
                    except ValueError:
                        continue
    except Exception:  # pragma: no cover - صورة لا تُفتح تُترك لمن يجرّب بعدها
        return None
    return None


def parse_timestamp(value: str) -> datetime | None:
    """يستخرج التاريخ والوقت من اسم ملف أو نص، أو يعيد None."""
    parts = parse_timestamp_parts(value)
    return parts[0] if parts is not None else None


def parse_datetime_text(value: str) -> datetime | None:
    """يحوّل نصاً أدخله المستخدم إلى تاريخ، بصيغ متسامحة."""
    value = value.strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d_%H%M%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            # صيغة لا تطابق هذا النص: يُجرَّب التالي، والفشل الكلي يُقال بعده.
            continue
    return parse_timestamp(value)


def day_folder(date: datetime) -> str:
    """اسم مجلد اليوم داخل Data، مثال: 07-Dec-2026."""
    return f"{date.day:02d}-{_MONTH_NAMES[date.month - 1]}-{date.year}"


def arabic_count(
    count: int,
    *,
    one: str,
    two: str,
    few: str,
    many: str,
    zero: str | None = None,
    two_accusative: str | None = None,
) -> str:
    """صيغة العدد العربية: صفر، ثم مفرد، واثنان، وجمع قلة، وجمع كثرة.

    كل معدود يمر من هنا. رقم بجانب مفرد ("1 صورة"، "3 معاينة"، "2 ملفات")
    ليس عربياً، وأي شاشة تكتب العدد بنفسها تخطئ في أحد الأربعة.
    """
    if count == 0:
        return zero if zero is not None else f"لا {few}"
    if count == 1:
        return one
    if count == 2:
        # «صورتان» فاعل، و«صورتين» مفعول أو مجرور. الصيغتان تُكتبان صريحتين
        # هنا لأن التثنية وحدها تتغيّر؛ وما فوقها واحد في الحالتين.
        return two_accusative if two_accusative is not None else two
    remainder = count % 100
    if 3 <= remainder <= 10:
        return f"{count} {few}"
    return f"{count} {many}"


def result_count(count: int, *, accusative: bool = False) -> str:
    """عدد نتائج البحث بالعربية: نتيجة واحدة، نتيجتان، 3 نتائج، 11 نتيجة."""
    return arabic_count(
        count,
        one="نتيجة واحدة",
        two="نتيجتان",
        two_accusative="نتيجتين" if accusative else None,
        few="نتائج",
        many="نتيجة",
        zero="لا نتائج",
    )


def category_count(count: int, *, accusative: bool = False) -> str:
    """عدد التصنيفات بالعربية: تصنيف واحد، تصنيفان، 3 تصنيفات، 11 تصنيفاً."""
    return arabic_count(
        count,
        one="تصنيف واحد",
        two="تصنيفان",
        two_accusative="تصنيفين" if accusative else None,
        few="تصنيفات",
        many="تصنيفاً",
        zero="لا تصنيفات",
    )


def human_bytes(size: int) -> str:
    """الحجم كما يُقرأ: 512 بايت، 980 كيلوبايت، 41 ميغابايت، 2.3 غيغابايت.

    رقم بلا وحدته لا يقول شيئاً، و``2.3`` بلا كسر عشري في الغيغابايت يخفي أن
    النسخة قد لا تتّسع في القرص.
    """
    if size < 1024:
        return f"{size} بايت"
    value = float(size)
    for unit in ("كيلوبايت", "ميغابايت"):
        value /= 1024
        if value < 1024:
            return f"{value:.0f} {unit}"
    return f"{value / 1024:.1f} غيغابايت"


def copy_report_text(report: dict) -> str:
    """جملة النسخة: ما نُسخ فعلاً، وحجمه، وأين، وما لم يُنسخ.

    تُبنى من تقرير ``Library.copy_to`` لا من تقدير: عدد الصور والباقي
    والبايتات كلها مما كُتب على القرص، وتعذّر النسخ يُقال بعدده وأوله باسمه.
    """
    copied = report["photos"] + report["other_files"]
    head = (
        f"نُسخت {photo_count(report['photos'])} و{file_count(report['other_files'])}"
        f" ({human_bytes(report['bytes'])}) إلى «{report['destination']}»."
    )
    if report["stopped"]:
        head = (
            f"أُوقف النسخ بعد {copied} من {report['total_files']} ملفاً: " + head
        )
    said = [head]
    if report["skipped"]:
        said.append("ولم تُنسخ المصغرات: مشتقة من الصور وتُبنى عند أول عرض.")
    if not report["db_copied"]:
        said.append("وتعذّر نسخ الفهرس، فتُبنى نسخة جديدة من الصور عند أول فتح.")
    if report["failures"]:
        first, reason = report["failures"][0]
        said.append(
            f"وتعذّر نسخ {file_count(len(report['failures']))}، أولهما «{first}»:"
            f" {reason}."
        )
    said.append("والصور الأصلية لم تُمسّ.")
    return " ".join(said)


def photo_count(count: int, *, accusative: bool = False) -> str:
    """عدد الصور بالعربية: رقم بجانب مفرد ليس عربياً.

    ``1 صورة`` خطأ، والصواب "صورة واحدة"، و"صورتان" للاثنتين، و"3 صور" إلى
    العشرة، ثم "11 صورة" لما بعدها.
    """
    if accusative and count == 2:
        # بعد فعل متعدٍّ: "حذف صورتين" لا "حذف صورتان"
        return "صورتين"
    return arabic_count(
        count, one="صورة واحدة", two="صورتان", few="صور", many="صورة", zero="لا صور"
    )


# جملة حالة «للقراءة فقط» في مكان واحد: الطبقة تقولها حين تُفتح المكتبة،
# والشاشة تعرضها في شريط ثابت مع مخرجيها. وكانت مكتوبة مرتين - نسخة هنا
# ونسخة في الشاشة - فظهرت الجملة نفسها مرتين على الشاشة (قيس 01:31: الشريط
# الأحمر ثم بطاقة حدث تحته بالجملة نفسها). فالنصّ واحد، والشاشة تعرف هذه
# الجملة بعينها فلا تعيدها كحدث.
READ_ONLY_NOTICE = (
    "فهرس المكتبة لا يمكن الكتابة عليه، فالمكتبة مفتوحة للعرض لا للتغيير: لا "
    "تُضاف صورة ولا تُحذف ولا يُحفظ قصّ أو تاريخ أو تصنيف حتى يُبنى فهرس "
    "جديد. وإن كان المجلد نفسه لا يُكتب فيه، فانسخ المكتبة بزرّ «انسخ المكتبة "
    "إلى مجلد» إلى مجلد يُكتب فيه ثم اختره من الإعدادات."
)


def file_count(count: int, *, accusative: bool = False) -> str:
    """عدد الملفات: ملف واحد، ملفان، 3 ملفات، 11 ملفاً."""
    return arabic_count(
        count,
        one="ملف واحد",
        two="ملفان",
        two_accusative="ملفين" if accusative else None,
        few="ملفات",
        many="ملفاً",
        zero="لا ملفات",
    )


def spot_count(count: int, *, accusative: bool = False) -> str:
    """عدد مواضع المكتبة (مجلد أو ملف) التي لم تُفحص: موضع واحد، موضعان، 3 مواضع."""
    return arabic_count(
        count,
        one="موضع واحد",
        two="موضعان",
        two_accusative="موضعين" if accusative else None,
        few="مواضع",
        many="موضعاً",
    )


def event_count(count: int, *, accusative: bool = False) -> str:
    """عدد أحداث الجلسة: حدث واحد، حدثان، 3 أحداث، 11 حدثاً."""
    return arabic_count(
        count,
        one="حدث واحد",
        two="حدثان",
        two_accusative="حدثين" if accusative else None,
        few="أحداث",
        many="حدثاً",
        zero="لا أحداث",
    )


def preview_count(count: int, *, accusative: bool = False) -> str:
    """عدد المعاينات المؤقتة: معاينة واحدة، معاينتان، 3 معاينات، 11 معاينة."""
    return arabic_count(
        count,
        one="معاينة واحدة",
        two="معاينتان",
        two_accusative="معاينتين" if accusative else None,
        few="معاينات",
        many="معاينة",
        zero="لا معاينات",
    )


def group_count(count: int, *, accusative: bool = False) -> str:
    """عدد مجموعات التكرار: مجموعة واحدة، مجموعتان، 3 مجموعات، 11 مجموعة."""
    return arabic_count(
        count,
        one="مجموعة واحدة",
        two="مجموعتان",
        two_accusative="مجموعتين" if accusative else None,
        few="مجموعات",
        many="مجموعة",
        zero="لا مجموعات",
    )


def isolate_rtl(text: str) -> str:
    """يعزل نصاً اتجاهياً (RLE…PDI) فلا يقلب السياق ترتيب أرقامه.

    الصفحة كلها من اليمين، لكن نصاً فيه رقم عربي-رقم يُعرض أحياناً بترتيب
    يسار-يمين: "14 من 40" تظهر "من 40 14". العزل يثبّت الترتيب.
    """
    return "\u202b" + text + "\u202c"


_PATH_SEPARATORS = re.compile(r"([/\\])")


def isolate_ltr(text: str) -> str:
    """يعزل اسماً لاتينياً داخل جملة عربية (LRI…PDI) فلا يزحزح كلماتها.

    وعلامة LRM بعد كل فاصل: مجلد عربي يليه اسم يبدأ بتاريخ يقرأ المحرّك
    رقمه رقماً عربياً، فينزلق الاسم أمام المجلد. قيس في نافذة حقيقية:
    ``/tmp/Data/عربي/2026-09-04_101010.jpg`` رُسم
    ``/tmp/Data/101010_04-09-2026/عربي.jpg``. العلامة تجعل كل مقطع يبدأ
    من اليسار، فيبقى المسار كما هو على القرص.
    """
    marked = _PATH_SEPARATORS.sub("\\1\u200e", text)
    return "\u2066" + marked + "\u2069"


def duration_count(seconds: float) -> str:
    """مدة بالعربية بعددها الصحيح: «أقل من ثانية»، «ثانيتان»، ثم جمعا القلة والكثرة."""
    if seconds < 1:
        return "أقل من ثانية"
    return isolate_rtl(
        arabic_count(
            int(round(seconds)),
            one="ثانية واحدة",
            two="ثانيتان",
            few="ثوانٍ",
            many="ثانية",
        )
    )


def folder_example(platform: str | None = None) -> str:
    """مثال مسار مجلد، لا ملف: حقل المجلد لا يُملأ بمسار صورة."""
    if (platform or os.name) == "nt":
        return r"C:\Users\me\Pictures"
    return "/home/me/Pictures"


def path_example(platform: str | None = None) -> str:
    """مثال مسار على النظام الذي يعمل عليه البرنامج، بلا شرطة مائلة معكوسة.

    مثال ويندوز يُعطى لمستخدم لينكس تعليمات كاذبة، والمثال هنا يتبع النظام.
    """
    if (platform or os.name) == "nt":
        return r"C:\Users\me\Pictures\photo.jpg"
    return "/home/me/Pictures/photo.jpg"


def progress_count(done: int, total: int) -> str:
    """عدّ التقدّم «14 من 40» معزولاً كي لا يظهر الرقمان معكوسين."""
    return isolate_rtl(f"{done} من {total}")


def format_date(date: datetime, time_known: bool = True) -> str:
    """عرض مختصر للتاريخ، مثال: 2026-12-07 · 02:26.

    إن كان الوقت مجهولاً يُعرض التاريخ وحده: 00:00 ليست ساعة، هي مكان خالٍ
    يوهم بأننا نعرفها.
    """
    if not time_known:
        return f"{date:%Y-%m-%d}"
    return f"{date:%Y-%m-%d} · {date:%H:%M}"


def format_date_ltr(date: datetime, time_known: bool = True) -> str:
    """نفس العرض السابق مع علامات اتجاه حتى يظهر صحيحاً في واجهة عربية."""
    return _LRM + format_date(date, time_known) + _LRM


# الحروف التي تُكتب بأشكال شائعة، ولكل شكل قاعدة. البحث لا يعرف أيّها كتب
# صاحب الصور، فيُسأل عن الكل: أحمد/احمد، مصطفى/مصطفي، صورة/صوره.
# الألف تتبدّل في أي موضع (مسألة/مسالة)، والياء والألف المقصورة والهاء
# والتاء المربوطة في آخر الكلمة وحدها - وإلا صار «بيت» يُبحث عنه ب«بىت»
# بلا سبب.
ANY_SPELLING_GROUPS: dict[str, str] = {"ا": "اأإآٱ"}
FINAL_SPELLING_GROUPS: dict[str, str] = {"ي": "يى", "ه": "هة"}
SPELLING_VARIANTS_LIMIT = 32
# التشكيل والتطويل: الفهرسة تُسقط التشكيل، فالبحث عنه يجب أن يُسقطه أيضاً،
# وإلا صار «صورهٌ» كلمة أخرى.
ARABIC_MARKS = "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652\u0670\u0640"


# كلمة تُسأل عن التاريخ: أرقام وفواصلها، أربعة محارف فأكثر. وأقل من ذلك رقم
# في اسم، لا تاريخ: «1» في «2026-01-01» ليس ما كتبه صاحب المكتبة.
DATE_QUERY = re.compile(r"^[0-9\-:/\.]{4,}$")


def looks_like_a_date(word: str) -> bool:
    """هل هذه الكلمة تسأل عن تاريخ؟ (‏2026، 2026-09، 09-01، 18:30)"""
    return bool(DATE_QUERY.match(word))


def looks_like_a_path(word: str) -> bool:
    """هل هذه الكلمة تسأل عن مسار؟ («a/IMG_1»، «صور/قديمة»، «jpg»).

    ما يراه صاحب المكتبة على البطاقة هو الاسم، والمسار في شاشة التفاصيل لمن
    يطلبه. فالمسار يُسأل حين يكتب مساراً (فيه فاصل) أو امتداداً، لا حين يكتب
    رقماً أو كلمة من الاسم.
    """
    if "/" in word or "\\" in word:
        return True
    # امتداد وحده («jpg») أو اسم ملف بامتداده («p.jpg»): كلاهما كتابة مسار.
    suffix = word[word.rfind(".") :] if "." in word else f".{word}"
    return suffix.lower() in IMAGE_EXTENSIONS


def spelling_variants(word: str) -> list[str]:
    """كل الكتابات الشائعة للكلمة، والكلمة كما كُتبت أولاً.

    القائمة تبدأ بالكلمة نفسها، فما كان يُوجد قبل التوسيع يبقى موجوداً بعده:
    التوسيع يوسّع ولا يُضيّق.

    ولا إعادة فهرسة هنا، لأن هذا التصميم لا يحتاجها: النص المخزَّن في الفهرس
    لم يتغيّر حرفاً، والذي توسّع هو الاستعلام وحده. فمكتبة قديمة تبدأ تجد
    الكتابتين لحظة تفتح، بلا ترحيل يُشغَّل مرتين ولا يُقطع في منتصفه. من
    يسأل بعد سنة «أين الترحيل؟» يجد الجواب هنا: لم يكن له عمل.
    """
    variants = [word]
    bare = "".join(char for char in word if char not in ARABIC_MARKS)
    if bare and bare != word:
        variants.append(bare)

    def grow(forms: str, final_only: bool) -> None:
        grown: list[str] = []
        for variant in variants:
            if variant not in grown:
                grown.append(variant)
            positions = (
                [len(variant) - 1] if final_only else list(range(len(variant)))
            )
            for position in positions:
                if position < 0 or position >= len(variant):
                    continue
                if variant[position] not in forms:
                    continue
                for target in forms:
                    candidate = (
                        variant[:position] + target + variant[position + 1 :]
                    )
                    if candidate not in grown:
                        grown.append(candidate)
        variants[:] = grown[:SPELLING_VARIANTS_LIMIT]

    for forms in ANY_SPELLING_GROUPS.values():
        grow(forms, final_only=False)
    for forms in FINAL_SPELLING_GROUPS.values():
        grow(forms, final_only=True)
    return variants


def default_name(path: Path, date: datetime) -> str:
    """اسم مقترح للصورة، مبني على اسم الملف إن احتوى على كلمات مفيدة."""
    stem = path.stem
    if parse_timestamp(stem):
        remainder = _TIMESTAMP_RE.sub("", stem).strip(" _-.")
        if remainder:
            return remainder
        return f"صورة {date:%Y-%m-%d}"
    return stem


def folder_of(rel_path: str) -> str:
    """مجلد الصورة داخل Data، أو "" إذا كانت في الجذر."""
    parent = Path(rel_path).parent.as_posix()
    return "" if parent == "." else parent


# محارف يمنعها ويندوز في اسم الملف، وأسماء أجهزة محجوزة عنده
UNSAFE_NAME_CHARS = '<>:"/\\|?*'
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)
NAME_LIMIT = 120


def is_safe_file_name(name: str) -> bool:
    """هل يصلح هذا الاسم ملفاً على كل الأنظمة، لا على هذا وحده؟

    لا يصلح إن حمل محرفاً يمنعه ويندوز (``:`` و``*`` وأخواتها)، أو محرف
    تحكم، أو انتهى بنقطة أو مسافة، أو كان اسماً محجوزاً لجهاز (CON, NUL,
    COM1…)، أو كان فارغاً أو ``.`` أو ``..``، أو تجاوز الطول المعقول.
    """
    if not name or name in (".", ".."):
        return False
    if len(name) > NAME_LIMIT:
        return False
    if any(ch in UNSAFE_NAME_CHARS or ord(ch) < 32 for ch in name):
        return False
    if name != name.strip() or name.endswith("."):
        return False
    return name.split(".")[0].strip().upper() not in RESERVED_NAMES


def safe_file_name(name: str, fallback: str = "ملف") -> str:
    """اسم ملف صالح على كل الأنظمة، مشتقاً من اسم قد لا يصلح.

    كل اسم يكتبه التطبيق يمر من هنا: مفتاح المعاينة، واسم البطاقة،
    والمصغرة، واسم التصدير. المحرف الممنوع يصير شرطة، بدل أن يُكتب ملف
    لا يستطيع ويندوز فتحه أصلاً.
    """
    cleaned = "".join(
        "-" if ch in UNSAFE_NAME_CHARS or ord(ch) < 32 else ch for ch in name
    )
    cleaned = cleaned.strip().rstrip(".").strip()
    if len(cleaned) > NAME_LIMIT:
        stem, dot, suffix = cleaned.rpartition(".")
        if dot and 0 < len(suffix) <= 10:
            cleaned = f"{stem[: NAME_LIMIT - len(suffix) - 1]}.{suffix}"
        else:
            cleaned = cleaned[:NAME_LIMIT]
        cleaned = cleaned.rstrip(".").strip()
    if not cleaned:
        return fallback
    if cleaned.split(".")[0].strip().upper() in RESERVED_NAMES:
        # "CON.jpg-" جذره ما زال CON، فالمحجوز هو الجذر: نغيّره هو
        cleaned = f"_{cleaned}"
    return cleaned


def thumb_file_name(rel_path: str) -> str:
    """اسم ملف المصغرة لصورة، من مسارها وحده.

    بصمة قصيرة من المسار الكامل، فلا يتشارك ملفان اسم مصغرة واحدة.
    """
    key = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:12]
    return safe_file_name(f"{key}.jpg")


def fit_file_name(rel_path: str) -> str:
    """اسم المصغرة الكاملة لصورة: النسبة محفوظة، فلا تُقصّ إلى مربع."""
    path = Path(thumb_file_name(rel_path))
    return safe_file_name(f"{path.stem}.fit{path.suffix}")


def card_file_name(thumb_name: str, digest: str) -> str:
    """اسم بطاقة مشتقة من مصغرة: بصمة محتواها في الاسم لا طابعها الزمني."""
    path = Path(thumb_name)
    return safe_file_name(f"{path.stem}.card-{digest}{path.suffix}")


def preview_key(rel_path: str, rotation: int, tilt: float, source: str) -> str:
    """بادئة اسم المعاينة: الصورة ودورانها وميلها وبصمة محتوى الأصل.

    ``source`` بصمة على شكل "حجم:تجزئة"، والنقطتان تمران من الدالة الواحدة
    التي تجعل الاسم صالحاً على كل نظام.
    """
    key = hashlib.md5(rel_path.encode("utf-8")).hexdigest()[:12]
    return safe_file_name(f"{key}-r{rotation % 4}-a{tilt:.1f}-{source}")


def preview_file_name(prefix: str, digest: str) -> str:
    """اسم ملف المعاينة من بادئتها وبصمة محتواها."""
    return safe_file_name(f"{prefix}-{digest}.jpg")


def export_file_name(stem: str, suffix: str, counter: int | None = None) -> str:
    """اسم نسخة التصدير، صالحاً على كل نظام مهما كان اسم الأصل.

    الامتداد داخل الاسم قبل الفحص، فلا يخرج الاسم بالامتداد عن الحد.
    """
    tail = f"-{counter}" if counter is not None else ""
    return safe_file_name(f"{stem}-edited{tail}{suffix}")


def file_hash(path: Path, sample: int = HASH_SAMPLE) -> str | None:
    """بصمة المحتوى: الحجم + SHA-256 لأول ``sample`` بايت، أو None عند الفشل."""
    digest = hashlib.sha256()
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            remaining = sample
            while remaining > 0:
                chunk = handle.read(min(remaining, 1 << 16))
                if not chunk:
                    break
                digest.update(chunk)
                remaining -= len(chunk)
    except OSError:
        # تعذّرت قراءة أول بايتات الملف (مقفول أو اختفى): بصمة جزئية مجهولة
        # ليست بصمة ناقصة، فتُعاد None ولا تُقارن.
        return None
    return f"{size}:{digest.hexdigest()}"


FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
GENERIC_READ = 0x80000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80


def open_photo(path: Path) -> BinaryIO:
    """يفتح صورة للقراءة دون أن يمنع حذفها أو نقلها من خارج التطبيق.

    على ويندوز يفتح CPython الملف عبر دالة وقت التشغيل، ومفردات المشاركة فيها
    قراءة وكتابة فقط ولا تعرف مشاركة الحذف (‎_SH_DENYNO‎ تسمح بالقراءة
    والكتابة). فما دامت الصورة مفتوحة يفشل حذفها أو نقلها من المستكشف
    (WinError 32)، وهو ما يراه المستخدم «التطبيق لا يتركني أحذف صورتي».

    هنا يُفتح المقبض بمشاركة الحذف أيضاً: التطبيق قارئ لا حاجز. الفتح يبقى
    قصيراً كما هو؛ الذي يتغير أن القراءة لم تعد تمنع المستخدم من التصرف في
    ملفه.
    """
    if os.name != "nt":
        return path.open("rb")
    kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - موجود على ويندوز فقط
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(
        str(path),
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if not handle or handle == ctypes.c_void_p(-1).value:
        # نفس خطأ النظام الذي كان يُرفع قبل التغيير، فيبقى وصف السبب كما هو
        last_error = getattr(ctypes, "get_last_error")()  # noqa: B009
        raise getattr(ctypes, "WinError")(last_error)  # noqa: B009
    msvcrt = importlib.import_module("msvcrt")
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    return os.fdopen(fd, "rb")


class ThumbNotMade(RuntimeError):
    """لم تُصنع المصغرة، ولا استثناء من النظام يفسّر ذلك.

    يُرفع داخل دفعة المصغرات ليمرّ بالعقد نفسه: يُسمّى ويُقال سببه، ويكمل
    الباقي.
    """


@dataclass
class ItemFailure[ItemT]:
    """عنصر فشل في دفعة: العنصر نفسه، والاستثناء، وسببه بالعربية."""

    item: ItemT
    error: BaseException
    reason: str


@dataclass
class BatchRun:
    """ما وقع لدفعة: كم تمّ، وهل أُوقفت، وما فشل ومن أي شيء."""

    done: int = 0
    cancelled: bool = False
    failures: list[ItemFailure[Any]] = field(default_factory=list)


def file_is_there(entry) -> bool:
    """هل ملف الصورة في مكانه الآن؟ سؤال يُسأل عن العنصر المعروض وحده.

    السؤال عن القرص لا عن الفهرس: الصفّ يقول ``status='ok'`` حتى يفحص البرنامج
    القرص من جديد، فصورة حُذفت من خارج البرنامج تبقى «سليمة» في الفهرس.
    وتعريف واحد هنا، والواجهة تعيد تصديره: النواة تسأله حين تُصحّح التواريخ،
    والواجهة تسأله حين تفصل الغائب قبل دفعة.
    """
    path = getattr(entry, "path", None)
    if path is None:  # pragma: no cover - صفّ بلا مسار لا يُرسم
        return True
    try:
        return Path(path).exists()
    except OSError:  # pragma: no cover - قرص لا يُقرأ
        return False


def run_batch[ItemT](
    items: Iterable[ItemT],
    action: Callable[[ItemT], object],
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[int, ItemT], None] | None = None,
) -> BatchRun:
    """يشغّل إجراءً على كل عنصر، وفشل عنصر واحد لا يوقف الباقي.

    العقد مكتوب مرة واحدة هنا: كل استثناء يُلتقط ويُسمّى عنصره ويُقال سببه
    بالعربية (``describe_io_error`` يعرف errno وأخطاء الفهرس)، ثم يكمل
    الباقي. كتب هذا المستودع الحلقة نفسها في سبعة مواضع، وكلٌّ منها بترتيب
    مختلف من الأنواع: واحد يلتقط OSError وValueError ولا يلتقط sqlite3.Error
    (فيتوقف التراجع عند أول قفل)، وآخر يلتقط الأنواع الثلاثة ولا يلتقط غيره.
    من يكتب الحلقة بنفسه سيكتبها ناقصة؛ هذا هو المكان الوحيد الذي تُكتب فيه.
    """
    run = BatchRun()
    for index, item in enumerate(items):
        if should_stop is not None and should_stop():
            run.cancelled = True
            break
        if progress is not None:
            progress(index, item)
        try:
            action(item)
        except Exception as error:  # noqa: BLE001 - العقد: عنصر واحد لا يُسقط الدفعة
            run.failures.append(ItemFailure(item, error, describe_io_error(error)))
            continue
        run.done += 1
    return run


def _with_names(
    progress: Callable[[int, int, str], None] | None, total: int
) -> Callable[[int, object], None] | None:
    """يكيّف تقدّم الدفعة (رقم، إجمالي، اسم) إلى ما يقبله ``run_batch``."""
    if progress is None:
        return None

    def adapted(index: int, item: object) -> None:
        progress(index, total, getattr(item, "name", str(item)))

    return adapted


def _fill_report_failure(report: object, run: BatchRun) -> None:
    """ينقل أول فشل من الدفعة إلى تقريرها: العدد والسبب واسم العنصر."""
    failures = getattr(run, "failures", [])
    if hasattr(report, "failed"):
        report.failed = len(failures)  # type: ignore[attr-defined]
    if failures:
        report.failure = failures[0].reason  # type: ignore[attr-defined]
        report.failure_name = getattr(failures[0].item, "name", "")  # type: ignore[attr-defined]


def file_stamp(path: Path) -> tuple[int, int] | None:
    """حالة الملف الرخيصة: الحجم وتاريخ التعديل بالنانوثانية.

    تُسأل قبل قراءة كاملة وبعدها: إن تطابقت فالبصمة المحفوظة تصف الملف نفسه
    الذي بين أيدينا، فتصلح لما يُعرض على الشاشة. ولا تصلح للحذف: الحذف يقرأ
    كل عضو كاملاً في لحظته (انظر ``dedupe_group``)، لأن الحجم والطابع قد
    يتطابقان ومحتوى الملف غيره.
    """
    try:
        info = path.stat()
    except OSError:
        # لا طابع زمني لملف غائب: من يسأل يميّز None عن طابع حقيقي.
        return None
    return (info.st_size, info.st_mtime_ns)


def full_hash(path: Path) -> str | None:
    """بصمة كاملة للملف. مطلوبة قبل أي حذف بدعوى التكرار."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        # الملف اختفى أو انقفل في أثناء القراءة: بصمة مجهولة لا بصمة ناقصة.
        return None
    return digest.hexdigest()


# -- البصمة اللونية ---------------------------------------------------------

# 4x4 خلية، كل خلية متوسط لونها في Lab: 48 بايت للصورة. شبكة مكانية لا
# هيستوغرام عام، لأن السؤال «هل هاتان الصورتان تبدوان متشابهتين» يحتاج أن
# يعرف أن الأزرق في اليسار والأحمر في اليمين، لا أن الصورة فيها أزرق وأحمر.
COLOUR_GRID = 4
# المقاس صار إعداداً محفوظاً لا ثابتاً في الشيفرة: الشبكة الأصغر تقيس ما
# تُظهره المصغرة بدقة، والأكبر تفقد المحتوى حين يتحرك بين الخلايا. القيمة
# هنا افتراضي فقط، والمحفوظ في ``meta`` هو المرجع.
COLOUR_GRID_META = "colour_grid"
# علامات خطوات تعبئة الأعمدة: وجود العمود ليس دليلاً على أن تعبئته وقعت.
TIME_KNOWN_META = "backfill_time_known"
DATE_SOURCE_META = "backfill_date_source"
# المصادر التي تجعل التاريخ مخمَّناً: وقت تعديل الملف (تاريخ النسخ)، أو صفّ
# رُحّل من قبل أن يُسجَّل مصدره. القاعدة واحدة، يقرأها الاستعلام واللوحة معاً،
# فلا تقول الشريحة «مخمَّن» عن صفّ تقول اللوحة إنه معروف.
DATE_SOURCE_USER = "user"
# المصادر الثلاثة التي يقرأها البرنامج بنفسه، بأسماء تُستعمل في الكود بدل
# نصوص متفرّقة: المنادي الذي يعرف من أين جاء التاريخ يمرّر أحدها.
DATE_SOURCE_NAME = "name"
DATE_SOURCE_EXIF = "exif"
DATE_SOURCE_MTIME = "mtime"
# كل مصدر يكتبه التطبيق في العمود. مصدر جديد يُضاف هنا أولاً، وإلا سقط في
# الفرع الأخير من كل قارئ يقرأ العمود وأخبر عن تاريخه بشيء غير صحيح.
# وtests/test_date_source_readers.py يمنع مقارنة بمصدر لا يعرفه هذا الثابت.
KNOWN_DATE_SOURCES: tuple[str, ...] = (
    DATE_SOURCE_NAME,
    DATE_SOURCE_EXIF,
    DATE_SOURCE_MTIME,
    DATE_SOURCE_USER,
)
GUESSED_DATE_SOURCES: tuple[str | None, ...] = (None, DATE_SOURCE_MTIME)
UNKNOWN_DATE_SOURCE_NOTE = "لا يُعرف من أين جاء التاريخ الحالي."


def is_guessed_date_source(source: str | None) -> bool:
    """هل هذا التاريخ مخمَّن (لا نعرف من أين جاء أو جاء من وقت النسخ)؟"""
    return source in GUESSED_DATE_SOURCES


def date_source_note(source: str | None) -> str:
    """جملة «من أين جاء التاريخ الحالي» في نافذة التصحيح، لكل مصدر معروف.

    الجملة هنا لا في الواجهة: مصدر جديد بلا جملة كان يظهر «لا يُعرف» وهو
    معروف، فيُكذّب التطبيق صاحبه في شيء يعرفه عن نفسه.
    """
    notes = {
        "name": "التاريخ الحالي من اسم الملف.",
        "exif": "التاريخ الحالي من بيانات الصورة نفسها.",
        "mtime": "التاريخ الحالي من وقت تعديل الملف، لا من الصورة.",
        DATE_SOURCE_USER: "التاريخ الحالي كتبته أنت، لا قرأه البرنامج.",
    }
    return notes.get(source or "", UNKNOWN_DATE_SOURCE_NOTE)
FOLDER_META = "backfill_folder"
COLOUR_GRIDS = (4, 8, 12)
# البصمة تُقرأ من المصغرة لا من الأصل: المصغرة هي ما يراه المستخدم،
# وأرخص بسبع مرات (0.83 مللي مقابل 6.03). البصمة القديمة من الأصل لا
# تُقارن ببصمة من المصغرة، فتُلغى مرة واحدة عند أول إقلاع بعد التغيير.
COLOUR_SOURCE_META = "colour_source"
COLOUR_SOURCE_THUMB = "thumbnail"
COLOUR_BYTES = COLOUR_GRID * COLOUR_GRID * 3

# المسافة جذر متوسط مربع الفرق في Lab (ΔE76) بين الخلايا. المقاسة على صور
# الاختبار: نفس الصورة معاد ضغطها 1.0-3.5، صورتان مختلفتان 18-60. الحد
# الافتراضي بينهما، ويُعرض للمستخدم ليغيّره بدل أن نخفي الرقم.
COLOUR_THRESHOLD_DEFAULT = 10.0
# الحد الافتراضي إعداد محفوظ أيضاً: الرقم يخص مكتبة المستخدم، لا الشيفرة.
COLOUR_THRESHOLD_META = "colour_threshold"
COLOUR_THRESHOLD_MIN = 2.0
COLOUR_THRESHOLD_MAX = 40.0

# متى تُدفع المعاملة أثناء حساب البصمات. المعاملة الطويلة تحجز كاتب الفهرس
# كله: قيس أن كتابة من اتصال آخر تنتظر 10 ثوانٍ ثم تفشل بـ database is
# locked، والحساب على صور حقيقية يستغرق دقائق. الدفع كل 400 صف أو كل 1.5
# ثانية يبقي الاحتجاز قصيراً أياً كان حجم الصورة: 400 صورة بحجم 9.5 ميغابايت
# تساوي نصف دقيقة احتجاز، والثانية والنصف تساوي عشرين صورة منها.
COLOUR_COMMIT_ROWS = 400
COLOUR_COMMIT_SECONDS = 0.5
# بعد كل دفع: مهلة قصيرة يجد فيها كاتب آخر القفل. قيس أن الدفع وحده لا يكفي:
# الحلقة تعيد أخذ القفل في ميكروثانية، فكاتب ينتظر يخسر السباق ويفشل رغم
# الدفع (2.0 ثانية ثم database is locked). بمهلة 20 مللي ثانية نجح في 1.23
# ثانية، والكلفة نحو 4% من زمن الحساب.
COLOUR_COMMIT_YIELD = 0.02


def _lab_of(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    """sRGB (0..255) إلى Lab بمرجع D65.

    حسبتُها هنا بدل ``Image.convert("LAB")``: تحويل PIL يخزّن المحور a
    بقيمة تنقلب عند الصفر (0 و255 لنفس اللون تقريباً)، فقرأتُ فرقاً 255 بين
    صورتين متطابقتين. الحساب المباشر لا يخفي شيئاً.
    """
    channels = []
    for value in rgb:
        fraction = value / 255.0
        channels.append(
            fraction / 12.92 if fraction <= 0.04045 else ((fraction + 0.055) / 1.055) ** 2.4
        )
    red, green, blue = channels
    x = (red * 0.4124 + green * 0.3576 + blue * 0.1805) / 0.95047
    y = red * 0.2126 + green * 0.7152 + blue * 0.0722
    z = (red * 0.0193 + green * 0.1192 + blue * 0.9505) / 1.08883

    def curve(value: float) -> float:
        return value ** (1 / 3) if value > 0.008856 else 7.787 * value + 16 / 116

    fx, fy, fz = curve(x), curve(y), curve(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def _lab_bytes(lab: tuple[float, float, float]) -> bytes:
    """Lab إلى ثلاث بايتات: L من 0..100، وa وb من -128..127 بإزاحة 128."""
    lightness, green_red, blue_yellow = lab
    return bytes(
        (
            max(0, min(255, round(lightness * 255 / 100))),
            max(0, min(255, round(green_red + 128))),
            max(0, min(255, round(blue_yellow + 128))),
        )
    )


def colour_signature(path: Path, grid: int = COLOUR_GRID) -> bytes | None:
    """بصمة لونية للصورة: 4x4 متوسط اللون في Lab، أو None إن تعذّرت القراءة."""
    return colour_signature_with_reason(path, grid)[0]


def colour_signature_with_reason(
    path: Path, grid: int = COLOUR_GRID
) -> tuple[bytes | None, str]:
    """البصمة، أو سبب تعذّرها نصاً.

    ``None`` بلا سبب يترك المستخدم أمام صورة لا تظهر في «قريبة لوناً» بلا
    كلمة تفسّر لماذا، ولا يترك للقارئ ما يسجّله. والسبب هنا وصف الخطأ كما
    وقع، لا تخمين.

    ``draft`` يجعل JPEG يفكّ نفسه بحجم صغير من البداية بدل فكّ 48 ميغابكسل
    ثم تصغيرها: الفرق عشرات المللي ثانية لكل صورة، ورقم يتكرر مع كل صورة
    في مكتبة.
    """
    try:
        with open_photo(path) as handle, Image.open(handle) as image:
            image.draft("RGB", (64, 64))
            picture = image.convert("RGB")
    except Exception as error:
        return None, f"{type(error).__name__}: {error}"
    return colour_signature_of(picture, grid), ""


def colour_signature_of(image: Image.Image, grid: int = COLOUR_GRID) -> bytes:
    """بصمة لونية لصورة في الذاكرة، بنفس شبكة المخزّنة بلا فرق.

    الالتقاط لا يملك مسار ملف، وبصمته يجب أن تُقاس بالمقياس نفسه الذي تقرأه
    المكتبة، وإلا صار للون مقياسان يختلفان بلا أن يظهر ذلك في الشاشة.
    """
    small = image.convert("RGB").resize((grid, grid), Image.Resampling.BOX)
    cells = [
        cast(tuple[int, int, int], small.getpixel((column, row)))
        for row in range(grid)
        for column in range(grid)
    ]
    return b"".join(_lab_bytes(_lab_of(cell)) for cell in cells)


def is_transient_index_error(message: str) -> bool:
    """قفل مؤقت في الفهرس: يُعاد، ولا يُسجَّل فشلاً في الصورة.

    أثناء دفع معاملة في الفهرس ينتظر الكاتب الآخر ثم يفشل بـ
    database is locked. صورة سليمة تعذّرت مصغرتها لهذا السبب ليست صورة
    فاشلة، وتسجيلاتها فشلاً تترك «تعذّرت» أبداً على صورة سليمة.
    """
    text = message.lower()
    return "database is locked" in text or "database table is locked" in text


# مهلة إعادة القفل العابر: نصف ثانية. رقم واحد في مكان واحد، لأن ما ينتظر
# نصف ثانية في العامل ينتظر مثلها في أي موضع آخر يقرأ الشرط نفسه.
RETRY_DELAY = 0.5


class TransientRetry:
    """قرار الإعادة وجدولها: أيّ فشل يُعاد، ومتى، وما ينتظر الآن.

    وهو غير ``COLOUR_COMMIT_YIELD`` ولو كان كلاهما رقماً صغيراً: تلك مهلة ترك
    دور لكاتب آخر (قرار بأن يذهب غيرك أولاً)، وهذه مهلة عودة (قرار بأن تعود
    أنت). كائن واحد يضمّ الاثنين يُقرأ بعد شهر سلوكاً واحداً.

    ولا يقفل بنفسه: مَن يملكه يملك طابور العمل أيضاً، و``_promote_retries``
    يزيل من هذا الجدول ويضيف إلى الطابور. قفلان بين خطوتين يفتحان نافذة
    يُضاف فيها المسار إلى الاثنين، فالقفل قفل المالك - و``clear`` عند النجاح
    يمحو أثر تلك النافذة إن وقعت.
    """

    def __init__(self, delay: float = RETRY_DELAY) -> None:
        self.delay = delay
        self._due: dict[str, float] = {}

    def accepts(self, message: str) -> bool:
        """هل هذا النصّ قفل عابر يُعاد، أم عطل يُسجَّل؟"""
        return is_transient_index_error(message)

    def schedule(self, key: str, now: float | None = None) -> float:
        """يجدول إعادة بعد المهلة، ويعيد الوقت المستحق."""
        due = (time.monotonic() if now is None else now) + self.delay
        self._due[key] = due
        return due

    def take_due(self, now: float) -> list[str]:
        """يُخرج ما حان وقته ويمحوه: الإعادة مرة واحدة، لا مرة لكل نداء."""
        due = [key for key, at in self._due.items() if at <= now]
        for key in due:
            del self._due[key]
        return due

    def clear(self, key: str) -> None:
        """ينسى إعادة منتظرة: العمل تمّ، فلا عودة إليه."""
        self._due.pop(key, None)

    def wait_seconds(self, now: float, ceiling: float = 1.0) -> float:
        """كم ينتظر العامل: أقرب استحقاق، أو الثانية الكاملة."""
        if not self._due:
            return ceiling
        return max(0.01, min(ceiling, min(self._due.values()) - now))

    def pending(self) -> int:
        return len(self._due)


def mean_rgb(image: Image.Image) -> tuple[int, int, int]:
    """لون المنطقة: متوسط كل بكسل فيها، لا بكسل واحد ولا زاوية.

    بكسل واحد يتغيّر مع التدرّج ومع تكبير الشاشة، ومن يلتقط لوناً من صورة
    يريد لون ما رآه. والتصغير إلى بكسل واحد بمُرشِّح BOX هو المتوسط نفسه
    الذي يُبنى به كل خلية في البصمة.
    """
    small = image.convert("RGB").resize((1, 1), Image.Resampling.BOX)
    return cast(tuple[int, int, int], small.getpixel((0, 0)))


def colour_signature_rgb(rgb: tuple[int, int, int]) -> bytes:
    """بصمة لون واحد: شبكة 4x4 كلها باللون نفسه.

    ليست تعريفاً ثانياً للمسافة: هي بصمة صورة بلون واحد بالضبط، فما يقيسه
    هذا المقياس بين لونين يقيسه مقياس الترابط اللوني بين صورتين.
    """
    return colour_signature_of(
        Image.new("RGB", (COLOUR_GRID, COLOUR_GRID), rgb)
    )


class ColourSquare(NamedTuple):
    """مربع لون: كما يُقرأ بالأرقام، وكما يُنسخ."""

    rgb: tuple[int, int, int]

    @property
    def hex(self) -> str:
        red, green, blue = self.rgb
        return f"#{red:02X}{green:02X}{blue:02X}"

    @property
    def rgb_text(self) -> str:
        red, green, blue = self.rgb
        return f"{red}, {green}, {blue}"


class ColourTool:
    """مربعات لون، واحد منها أصل، والباقي يُقاس إليه بالمقياس نفسه.

    الأصل اختيار لا ترتيب: أي مربع يُختار يصير الأصل، وكل الباقي يُقاس إليه
    في اللحظة. وحذف الأصل يسلّم الأصل إلى أول مربع باقٍ، فلا تبقى النافذة
    بلا أصل ولا تُقارن بمربع لم يعد موجوداً.
    """

    def __init__(self, squares: int = 2) -> None:
        self.squares: list[ColourSquare] = [
            ColourSquare((255, 255, 255)) for _ in range(max(1, squares))
        ]
        self.reference = 0

    def set(self, index: int, rgb: tuple[int, int, int]) -> None:
        """لون مربع موجود: يُستبدل لونه وحده."""
        if 0 <= index < len(self.squares):
            self.squares[index] = ColourSquare(rgb)

    def add(self, rgb: tuple[int, int, int]) -> int:
        self.squares.append(ColourSquare(rgb))
        return len(self.squares) - 1

    def remove(self, index: int) -> None:
        """حذف مربع: لا تُترك النافذة بلا مربع، والأصل ينتقل إن كان هو المحذوف."""
        if not (0 <= index < len(self.squares)) or len(self.squares) <= 1:
            return
        del self.squares[index]
        if index < self.reference:
            self.reference -= 1
        elif index == self.reference:
            self.reference = min(index, len(self.squares) - 1)
        self.reference = max(0, min(self.reference, len(self.squares) - 1))

    def set_reference(self, index: int) -> None:
        if 0 <= index < len(self.squares):
            self.reference = index

    def comparisons(self) -> list[tuple[int, float]]:
        """كل مربع ومسافته إلى الأصل: الأصل نفسه صفر، والباقي بالمقياس."""
        if not self.squares:
            return []
        base = colour_signature_rgb(self.squares[self.reference].rgb)
        found: list[tuple[int, float]] = []
        for index, square in enumerate(self.squares):
            if index == self.reference:
                found.append((index, 0.0))
            else:
                found.append(
                    (index, colour_distance(base, colour_signature_rgb(square.rgb)))
                )
        return found


def colour_distance(left: bytes | None, right: bytes | None) -> float:
    """مسافة بصرية بين بصمتين، أو لا نهاية إن غابت إحداهما.

    L مقيسة 0..255 في هذه البصمة، فتُحوَّل إلى 0..100 قبل الطرح حتى لا
    تطغى الإضاءة على اللون.
    """
    if not left or not right:
        return math.inf
    # الطول نفسه هو الشبكة: بصمة 8x8 لا تُقارن ببصمة 4x4، والطول المختلف
    # يعني أن إحداهما بقيت من إعداد سابق، فلا نقرأها كتشابه.
    if len(left) != len(right) or len(left) % 3:
        return math.inf
    cells = len(left)
    total = 0.0
    for index in range(0, cells, 3):
        lightness = (left[index] - right[index]) * (100.0 / 255.0)
        green_red = (left[index + 1] - 128) - (right[index + 1] - 128)
        blue_yellow = (left[index + 2] - 128) - (right[index + 2] - 128)
        total += lightness * lightness + green_red * green_red + blue_yellow * blue_yellow
    return math.sqrt(total / (cells // 3))


def picture_source(entry: Entry) -> str:
    """مسار صورة موجود فعلاً للعرض: البطاقة، ثم المصغرة، ثم الأصل.

    Flet يرفع استثناءً حين يُعطى مساراً غير موجود، ويسقط التطبيق كله لا
    البطاقة وحدها. والمصغرة قد تُحذف من الكاش والفهرس ما زال يقول إنها
    موجودة، فالسؤال عن الملف عند الرسم أرخص من إسقاط الشاشة.
    """
    for candidate in (entry.card_path, entry.thumb_path):
        if candidate is not None and candidate.exists():
            return str(candidate)
    return str(entry.path)


def card_path_of(thumb_path: Path | None) -> Path | None:
    """مسار مصغرة البطاقة المشتقة من مصغرة الصورة، أو None."""
    if thumb_path is None:
        return None
    return thumb_path.with_name(f"{thumb_path.stem}.card{thumb_path.suffix}")


# حارس فقط: ملف مصدَّر وضعه المستخدم داخل Data بيده لا يصبح صورة جديدة.
# القاعدة الأساسية هي أن التصدير يكتب في مجلد Edited خارج Data.
EDITED_NAME = re.compile(r"-edited(-\d+)?$", re.IGNORECASE)

# بادئة الملف المؤقت للتصدير: تقول لمن الملف، فيُزال بلا سؤال عند التصدير التالي.
EXPORT_PARTIAL_PREFIX = ".ImageLibriry-"
# وما كُتب في الدقيقة الأخيرة قد يكون تصديراً جارياً الآن، فلا يُمسّ.
EXPORT_PARTIAL_GRACE = 60.0
EXPORT_FORMATS: dict[str, str] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
}


def inscribed_box(width: int, height: int, angle: float) -> tuple[int, int, int, int]:
    """أكبر مستطيل بنفس النسبة يقع داخل المستطيل بعد تسويته بزاوية.

    الدوران يترك مثلثات فارغة عند الأطراف، وهذه الدالة تحسب المنطقة التي لا
    تحتويها، فيُقص ما حولها بدل أن تظهر بالأسود.
    """
    radians = math.radians(abs(angle) % 90)
    sin_a, cos_a = abs(math.sin(radians)), abs(math.cos(radians))
    if sin_a < 1e-6 or width < 2 or height < 2:
        return (0, 0, width, height)
    side_long, side_short = (width, height) if width >= height else (height, width)
    if side_short <= 2 * sin_a * cos_a * side_long or abs(sin_a - cos_a) < 1e-10:
        half = 0.5 * side_short
        if width >= height:
            fit_width, fit_height = half / sin_a, half / cos_a
        else:
            fit_width, fit_height = half / cos_a, half / sin_a
    else:
        cos_2a = cos_a * cos_a - sin_a * sin_a
        fit_width = (width * cos_a - height * sin_a) / cos_2a
        fit_height = (height * cos_a - width * sin_a) / cos_2a
    scale = min(fit_width / width, fit_height / height, 1.0)
    new_width = max(1, int(round(width * scale)))
    new_height = max(1, int(round(height * scale)))
    left = (width - new_width) // 2
    top = (height - new_height) // 2
    return (left, top, left + new_width, top + new_height)


def adjusted_picture(image: Image.Image, rotation: int, angle: float) -> Image.Image:
    """الصورة كما يراها المستخدم: اتجاه EXIF، ثم ربع دورة، ثم تسوية.

    التسوية تقصّ ما حول أكبر مستطيل داخلها، فلا تظهر مثلثات سوداء عند الأطراف،
    والقص الذي يختاره المستخدم يأتي بعدها فيتجنّب ما فُقد.

    هذه هي الوصفة الوحيدة لصورة من سجل: المصغرة والبطاقة والمعاينة والمصغرة
    الكاملة والتصدير تمرّ كلها من هنا. وأي مسار جديد يرسم صورة يمرّ منها ولا
    يكتب وصفة ثانية - بناء المصغرة كان يمرّ من اتجاه EXIF وحده، فصار التدوير
    يُكتب في الفهرس ولا يُرى على الشاشة، ويظهر في المصدَّر وحده.
    """
    picture = ImageOps.exif_transpose(image)
    steps = rotation % 4
    if steps:
        picture = picture.rotate(-90 * steps, expand=True)
    if angle:
        picture = picture.rotate(angle, resample=Image.Resampling.BICUBIC)
        picture = picture.crop(inscribed_box(*picture.size, angle))
    return picture


def is_network_path(path: Path) -> bool:
    """هل يقع المسار على مشاركة شبكية (UNC على ويندوز)؟"""
    text = str(path)
    return text.startswith("\\\\") or text.startswith("//")


class SingleInstance:
    """قفل ملف يمنع نافذتين من امتلاك الفهرس نفسه في الوقت نفسه."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._handle: BinaryIO | None = None

    def acquire(self) -> bool:
        """يعيد True إذا صار القفل لنا، وFalse إذا كان البرنامج يعمل بالفعل."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # المقبض يبقى مفتوحاً ما دام القفل مطلوباً، فمدير السياق لا يصلح هنا
        handle = open(self.path, "a+b")  # noqa: SIM115
        try:
            if sys.platform == "win32":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            if sys.platform == "win32":
                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            # تحرير قفل عند الإغلاق: لا شيء يُفعل بفشله، وإغلاق المقبض بعده
            # يُسقط القفل معه. الاستمرار هنا هو السلوك الصحيح لا تسامح.
            pass
        self._handle.close()
        self._handle = None


# ---------------------------------------------------------------------------
# عنصر صورة
# ---------------------------------------------------------------------------


@dataclass
class CategoryNode:
    """تصنيف في الشجرة: مساره الكامل وأبناؤه المباشرون."""

    path: str
    children: list[CategoryNode] = field(default_factory=list)


@dataclass
class Entry:
    """صورة واحدة داخل المكتبة."""

    rel_path: str
    name: str
    date: datetime
    path: Path
    thumb_path: Path | None = None
    card_thumb: Path | None = None
    fit_view: Path | None = None
    crop: list[int] | None = None
    rotate: int = 0
    angle: float = 0.0
    content_hash: str | None = None
    size: int = 0
    mtime: float = 0.0
    status: str = "ok"
    time_known: bool = True
    # 'name' أو 'exif' أو 'mtime' أو None (صفّ قديم، مصدره غير معروف)
    date_source: str | None = None

    @property
    def display_date(self) -> str:
        return format_date(self.date, self.time_known)

    @property
    def has_thumbnail(self) -> bool:
        # لا نلمس القرص هنا: وجود المصغرة معروف من الفهرس، والمصغرة المفقودة
        # تُصلَح أثناء الفحص (scan) لا أثناء رسم الشبكة.
        return self.thumb_path is not None

    @property
    def missing(self) -> bool:
        """ملفها اختفى من Data لكن بياناتها الوصفية محفوظة."""
        return self.status == "missing"

    @property
    def card_path(self) -> Path | None:
        """مصغرة البطاقة كما هي في الفهرس، بلا أي نداء على القرص."""
        return self.card_thumb


class _EntryMap(dict):
    """خريطة السجلات: تُبنى الصفوف من الفهرس عند الطلب لا عند الإقلاع.

    الواجهة تطلب صفحة واحدة، فلا معنى لبناء عشرات الآلاف من الكائنات قبل
    رسم أول صورة. أي استخدام يقوم بالتكرار على الخريطة (اختبارات، كود قديم)
    يحمّل الكل أولاً، فتبقى الدلالة كما كانت.
    """

    def __init__(self, library: Library) -> None:
        super().__init__()
        self._library = library

    def __getitem__(self, key: str) -> Entry:
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        row = self._library.row(key)
        if row is None:
            raise KeyError(key)
        entry = self._library.entry_from_row(row)
        dict.__setitem__(self, key, entry)
        return entry

    def get(self, key: str, default=None):
        """مثل ``dict.get``: الغياب يعيد الافتراضي ولا يرفع، فيُبتلع ``KeyError`` عمداً."""
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key) -> bool:
        return dict.__contains__(self, key) or self._library.row(str(key)) is not None

    def _load_all(self) -> None:
        self._library.fill(self)

    def __len__(self) -> int:
        self._load_all()
        return dict.__len__(self)

    def __iter__(self):
        self._load_all()
        return dict.__iter__(self)

    def __eq__(self, other) -> bool:
        self._load_all()
        return dict.__eq__(self, other)

    def __ne__(self, other) -> bool:
        return not self.__eq__(other)

    def keys(self):
        self._load_all()
        return dict.keys(self)

    def values(self):
        self._load_all()
        return dict.values(self)

    def items(self):
        self._load_all()
        return dict.items(self)

    def __repr__(self) -> str:  # pragma: no cover - للتشخيص فقط
        return f"<EntryMap cached={dict.__len__(self)}>"


# ---------------------------------------------------------------------------
# المكتبة
# ---------------------------------------------------------------------------


@dataclass
class ScanReport:
    """نتيجة فحص Data: ما فُحص، وما أُضيف، وما تغيّر محتواه، وما فقد مصغرته."""

    checked: int = 0
    added: int = 0
    changed: int = 0
    invalidated: int = 0
    # ملفات اختفت بين سرد المجلد وقراءته، ومجلدات اختفت في الأثناء: تُتخطّى
    # وتُعدّ، ولا تُسقط الفحص كله.
    vanished: int = 0
    lost_dirs: list[str] = field(default_factory=list)
    # كم صورة في المجلد كله، وهل أُوقف الفحص في منتصفه.
    planned: int = 0
    cancelled: bool = False
    # صور تعذّرت قراءتها أو كتابتها فتُخطّيت: تُسمّى أولها ويُقال سببها، ويكمل
    # الفحص على الباقي. صورة واحدة لا تُسقط فحص مكتبة كلها.
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    # مجلدات موجودة على القرص وتعذّر سردها (لا صلاحية مثلاً): ليست مفقودة،
    # وصورها لا تُعلَن مفقودة، وتُسمّى على الشاشة.
    unreadable_dirs: list[str] = field(default_factory=list)
    # عناصر (ملفات أو مجلدات) تعذّر فحص وجودها أثناء السرد: ليست مفقودة، وما
    # تحتها لا يُعلَن مفقوداً، وتُسمّى على الشاشة.
    unreadable_entries: list[str] = field(default_factory=list)
    # صور تغيّر محتواها فأُسقط قصّها وتدويرها وتسويتها: إعدادات كانت تصف
    # الصورة السابقة. تُسمّى أولها، ويُقال العدد.
    cleared_edits: int = 0
    cleared_edits_name: str = ""
    # نص واحد يصف ما تُخطّي أثناء الفحص، أو "" إن لم يُتخطَّ شيء. يُعرض في
    # شريط التحذيرات وفي رسالة عابرة معاً، فمصدره واحد.
    trouble: str = ""

    @property
    def partial(self) -> bool:
        """هل الفحص لم ينظر إلى المكتبة كلها؟

        عدد «أُضيف» يُبنى على ما مشى عليه الفحص؛ ومنطقة لم تُقرأ تجعله عدداً
        ناقصاً يقرأه المستخدم كأنه كامل («0 أُضيف» ومجلد لم يُقرأ قط).
        """
        return bool(self.unreadable_dirs or self.unreadable_entries or self.lost_dirs)


@dataclass
class PreviewReport:
    """ما جرى في تنظيف المعاينات: كم حُذفت، وكم تحرّر، وما تعذّر.

    ملف المعاينة قد يكون مفتوحاً في نافذة العرض (ويندوز يقفل الملف المعروض)،
    فحذفه يفشل بلا أن يكون شيء تالفاً. الحلقة كانت بلا حارس: أول ملف مقفول
    يُسقط التنظيف كله، فلا يُحذف ما بعده ولا تُقال كلمة.
    """

    deleted: int = 0
    freed: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""


@dataclass
class RenameReport:
    """ما جرى في إعادة تسمية تصنيف: كم صورة انتقلت، وكم كانت منتقلة أصلاً، وما فشل.

    ``already`` ليس تفصيلاً: إعادة تسمية انقطعت في منتصفها تترك صوراً في
    مسارها الجديد وصفوفها قديمة، فالدورة التالية تجدها منتقلة وتُصحّح صفّها
    بلا نقل ثانٍ. والعدد يقوله بدل أن يُخفيه.
    """

    planned: int = 0
    moved: int = 0
    # صفوف وجدت ملفها في المسار الجديد: نقل المجلد حملها في هذه المحاولة، أو
    # محاولة سابقة حملتها. فلا يصلح هذا العدّ وحده دليلاً على انقطاع سابق —
    # في إعادة تسمية عادية كل الصفوف «منتقلة أصلاً».
    already: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    # محاولة سابقة نقلت المجلد فعلاً (المجلد القديم غير موجود عند البدء):
    # هذا هو الدليل، لا ``already``.
    resumed: bool = False
    # صور ذهب ملفها: صفّها ينتقل مع التصنيف (الفهرس بيانات لا قرص)، وملفها لا
    # يُنقل لأنه ليس هناك. وكانت تُسقط التسمية كلها برسالة «أعد المحاولة
    # لتكمل الباقي» — وهي دعوة إلى محاولة ستفشل أبداً.
    gone: list[str] = field(default_factory=list)


@dataclass
class DuplicateState:
    """ثلاث حالات لمجموعات التكرار، كما تُقاس على القرص بالرخيص."""

    # كل أعضائها موجودون وحالتهم هي التي خُتمت لحظة الإعلان أو التحقق.
    intact: list[list[str]] = field(default_factory=list)
    # عضو تغيّر ملفه (حجمه أو طابعه) بعد الإعلان: لم تعد متطابقة كما أُعلنت.
    changed: list[list[str]] = field(default_factory=list)
    # عضو بلا ملف على القرص.
    broken: list[list[str]] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.intact) + len(self.changed) + len(self.broken)


@dataclass
class TrashState:
    """ما في السلة: صفوف، ومنها ما ملفه موجود فعلاً، وما ملفه ذهب."""

    rows: int = 0
    restorable: int = 0
    # أسماء الصور التي بقي صفّها في السلة وذهب ملفها من القرص.
    lost: list[str] = field(default_factory=list)


@dataclass
class IntegrityReport:
    """ما يقوله الفهرس وما يقوله القرص، بلا إصلاح.

    يفترق الاثنان حين يُنقل ملف أو يُحذف من خارج البرنامج، أو حين يفشل نقل
    نصفه: صفّ بلا ملف، أو ملف بلا صفّ. التقرير يعدّ الحالتين ويسمّي أوّلهما،
    ولا يصلح شيئاً - الإصلاح يحتاج قرار إنسان (أي النسختين الصحيحة، وهل يُعاد
    الصفّ أم يُحذف)، وإصلاح يخمّن يمحو اسم صورة وقصّها ودورانها.
    """

    # صفوف سليمة في الفهرس: ما تتوقّعه المكتبة على القرص.
    rows: int = 0
    # صفوف سليمة لا ملف لها على القرص: الصورة اختفت من تحت الفهرس.
    missing: list[str] = field(default_factory=list)
    # صفوف سبق أن عرف الفهرس أن ملفها غائب (status='missing')، وملفها
    # ما زال غائباً: يُقاس على القرص الآن، لا يُقرأ من العمود وحده.
    known_missing: list[str] = field(default_factory=list)
    # صفوف معلّمة بأن ملفها غائب وملفها في مكانه: عاد من نسخة احتياطية أو
    # بيد صاحبه. ليست «غائبة من فحص سابق» — ذلك خبر عن الماضي يُقرأ كخبر عن
    # الحاضر — وليست سليمة، فالفهرس يقول غائبة والقرص يقول حاضرة.
    returned: list[str] = field(default_factory=list)
    # ملفات صور في Data لا صفّ لها: ستُضاف صوراً جديدة بلا تعديلاتها.
    untracked: list[str] = field(default_factory=list)
    # صفوف في السلة لا ملف لها فيها: لا يمكن استرجاعها.
    missing_in_trash: list[str] = field(default_factory=list)
    # مجلدات اختفت من القرص بين المشي وقراءته: ما فيها لم يُقارَن.
    lost_folders: list[str] = field(default_factory=list)
    # مجلدات وعناصر قائمة تعذّر فحصها (صلاحية أو عطل قرص): ما فيها لم يُنظر
    # إليه أصلاً. وهذا ثالث ما يقوله التقرير، لا تفصيلاً في الاثنين الآخرين:
    # تقرير وُجد ليقول الفرق بين الفهرس والقرص لا يجوز أن يسكت عن الأماكن
    # التي لم ينظر إليها، لأن سكوته هناك يصير عدداً خاطئاً.
    unreadable: list[str] = field(default_factory=list)
    # صفوف في الفهرس داخل منطقة لم تُقرأ: لا يُقال إن ملفها غائب (لم يُنظر)
    # ولا إنها سليمة (لم تُقَس).
    unchecked: list[str] = field(default_factory=list)
    # صفوف سليمة بلا مصغرة على القرص: الشبكة تعرض مكانها فراغاً.
    no_thumbnail: list[str] = field(default_factory=list)
    # صفوف مصغرتها موجودة وبطاقتها غائبة: البطاقة تُبنى من المصغرة، فغيابها
    # يعني عملاً لم يُكمل، لا صورة تالفة.
    no_card: list[str] = field(default_factory=list)
    # مصغرة أقدم من الصورة التي بُنيت منها: الصورة تغيّرت من خارج البرنامج
    # (استُبدلت أو عُدّلت) والمصغرة ما زالت تصف ما كان. وهذا لا يمسك تغييراً في
    # إعدادات الصورة (تدوير أو قص) لأن ملف الأصل لا يتغيّر عنده؛ لذلك يُسمّى
    # الفحص بما يقيسه لا بما نتمنّى أن يقيسه.
    stale_derived: list[str] = field(default_factory=list)
    # مصغرة بُنيت بإعدادات غير الإعدادات الحالية (تدوير أو تسوية أو قص تغيّر
    # بعد بنائها): هذا هو عطل التدوير نفسه - المصغرة موجودة وتبدو سليمة وتصف
    # حالة لم تعد الصورة عليها.
    stale_settings: list[str] = field(default_factory=list)
    # مصغرة لم تُقس قط (بصمتها NULL): ليست سليمة ولا سيئة، بل غير مقيسة. ولا
    # تُعدّ اتفاقاً، وإلا أعطى أول فحص على مكتبة قديمة درجة كاملة للصفوف التي
    # لم ينظر إليها.
    unmeasured: list[str] = field(default_factory=list)
    # بقايا إعادة بناء انقطعت في منتصفها: المصغرة القديمة نُحّيت إلى
    # ``<name>.rebuild`` والجديدة لم تُبنَ (انقطع التيار أو أُغلق البرنامج).
    # الصفّ يشفى بإعادة بنائه، لأن الباني يستعيد البقية بدل أن يهملها، لكن
    # الملف يبقى على القرص حتى يُعاد بناء ذلك الصفّ - فيُعدّ هنا حتى لا تصير
    # بقايا لا يعرف بها أحد ولا يجدها شيء.
    orphan_backups: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        """هل الأعداد أقلّ من الحقيقة لأن مناطق لم تُقرأ؟

        الأعداد في هذا التقرير تُبنى مما مشى عليه الفحص؛ ومنطقة لم تُقرأ
        تجعل «3 في المجلد بلا صفّ» عدداً ناقصاً يقرأه المستخدم كأنه كامل.
        """
        return bool(self.unreadable or self.lost_folders or self.unchecked)

    @property
    def clean(self) -> bool:
        """هل اتفق الاثنان؟ المجلدات التي تعذّرت قراءتها لا تُعدّ اتفاقاً."""
        return not (
            self.missing
            or self.returned
            or self.untracked
            or self.missing_in_trash
            or self.lost_folders
            or self.unreadable
            or self.unchecked
            or self.no_thumbnail
            or self.no_card
            or self.stale_derived
            or self.stale_settings
            or self.unmeasured
            or self.orphan_backups
        )


def is_disk_full(error: BaseException) -> bool:
    """هل الفشل سببه امتلاء القرص؟ يوقف الدفعة بدل تكرار المحاولة عليها."""
    if getattr(error, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", None)):
        return True
    return isinstance(error, sqlite3.Error) and "full" in str(error).lower()


class UserFacingError(Exception):
    """أصل مشترك لاستثناءات هذا المستودع التي تحمل رسالة عربية للمستخدم.

    وجوده يجعل ``describe_io_error`` يحكم بالنوع لا بشكل النصّ: أي استثناء
    يرثه نصّه كُتب لصاحب المكتبة فيمرّ كما هو، وما لا يرثه نصّه من النظام.
    """


class UserFacingValueError(ValueError, UserFacingError):
    """رفض مكتوب لصاحب المكتبة (اسم فارغ، تصنيف موجود، مجلد مرفوض).

    يرث ``ValueError`` لأن كل مستدعٍ في هذا المستودع يلتقط ``ValueError``
    حين يريد أن يرفض، ويرث ``UserFacingError`` كي يمرّ نصّه العربي كما هو
    ولا تستبدله جملة عامة.
    """


def describe_io_error(error: BaseException, place: str = "مجلد المكتبة") -> str:
    """سبب فشل الكتابة بلغة المستخدم، لا برقم النظام.

    القرص الممتلئ هو أكثر سبب يلقاه المستخدم، ورسالة النظام عنه لا تقول له
    ما يفعل؛ والباقي يُقال باسمه المألوف. و``place`` اسم المكان الذي تعذّرت
    الكتابة فيه: التصدير يكتب في مجلد اختاره المستخدم لا في مجلد المكتبة،
    وتسمية المكان الخطأ ترسل صاحبه إلى صلاحيات مجلد سليم (قيس 19:49).
    """
    code = getattr(error, "errno", None)
    if code == errno.ENOSPC:
        return "القرص ممتلئ، فلا مساحة لنسخ الصور"
    if code == errno.EROFS:
        return "القرص للقراءة فقط"
    # ويندوز يرفع PermissionError لملف مفتوح في برنامج آخر، ورسالة «لا صلاحية
    # للكتابة في مجلد المكتبة» تُرسل صاحبه إلى صلاحيات مجلد سليم. والفرق في
    # winerror: 32 مشاركة، و33 قفل.
    if getattr(error, "winerror", None) in (32, 33):
        return "الملف مفتوح في برنامج آخر، فلم يُنقل"
    if code in (errno.EACCES, errno.EPERM):
        return f"لا صلاحية للكتابة في {place}"
    if code == errno.ENOENT:
        # بلا «في أثناء النسخ»: الجملة الواحدة تُقرأ في أربعة مسارات، وفي
        # ثلاثة منها لا نسخ أصلاً — التصدير حين تكون الصورة قد اختفت قبل أن
        # يبدأ، والنقل إلى تصنيف، والنقل إلى السلة (نقل لا نسخ). والرابع
        # (نسخ الاستيراد) هو الوحيد الذي تصدق فيه اللحظة. فالتسمية الصادقة في
        # الأربعة: الشيء اختفى، والفعل الذي تعذّر يقوله اسم المسار في السطر.
        return "اختفى الملف أو المجلد"
    if code == errno.ENAMETOOLONG:
        return "اسم الملف أطول من الحد الذي يقبله النظام"
    if code == getattr(errno, "EDQUOT", None):
        return "الحصة المخصّصة لك على القرص انتهت"
    if isinstance(error, sqlite3.Error):
        # خطأ الفهرس لا يحمل errno، فكان نصه الإنجليزي يعبر إلى رسالة عربية:
        # "database or disk is full" بدل «القرص ممتلئ». وهو أرجح ما يلقاه
        # المستخدم حين يمتلئ القرص، لأن الفهرس يُكتب قبل الصور غالباً.
        text = str(error).lower()
        if "full" in text:
            return "القرص ممتلئ، فلا مساحة لكتابة فهرس المكتبة"
        if "readonly" in text or "read-only" in text:
            return "ملف فهرس المكتبة للقراءة فقط"
        if "locked" in text or "busy" in text:
            return "فهرس المكتبة مشغول بعملية أخرى"
        if "malformed" in text or "not a database" in text or "corrupt" in text:
            return "فهرس المكتبة تالف"
        if "unable to open" in text or "can't open" in text or "cannot open" in text:
            return "تعذّر فتح فهرس المكتبة"
        return "خطأ في فهرس المكتبة"
    # صورة لا تُقرأ: نصّ مكتبة الصور إنجليزي ("cannot identify image file")،
    # وهو أرجح سبب لفشل مصغرة. النصّ الخام يبقى في السجل، ويُقال هنا بالعربية.
    text = str(error).lower()
    if (
        "cannot identify image" in text
        or "image file is truncated" in text
        or "broken data stream" in text
    ):
        return "تعذّرت قراءة الصورة، فقد تكون تالفة أو لم يكتمل تنزيلها"
    # استثناءات هذا المستودع تحمل رسالة عربية كُتبت لصاحب المكتبة (مثل
    # ``PhotoLeftAtNewPath`` التي تسمّي المسارين)، وهي أنفع من أي جملة عامة،
    # فتمرّ كما هي. والحكم بالنوع لا بالنصّ: النوع هو ما يُعرف أصله، والنصّ
    # يُخمَّن أصله من شكله - ونصّ نظام فيه مسار عربي يمرّ لو حكمنا بالحروف.
    # وما ليس منّا نصّه لا يُقرأ، والتفصيل لا يضيع: هو في السجل بنوعه ونصّه
    # (``failure_record``).
    if isinstance(error, UserFacingError):
        return str(error)
    return "خطأ غير متوقع لم يعرفه البرنامج"


REASON_LIMIT = 300
# الألف التي تلي لاماً تُرسم معها في بعض المحارف (لا): قطعٌ بينهما يترك لاماً
# وحدها، وهي حرف مكسور لا كلمة مقصوصة.
_LAM = "\u0644"
_ALEF_FORMS = "\u0622\u0623\u0625\u0627"


def _cut_safe(text: str, limit: int) -> int:
    """موضع قطع لا يفصل حرفاً عن علاماته ولا لاماً عن ألفها."""
    cut = min(limit, len(text))
    while cut > 0:
        following = text[cut] if cut < len(text) else ""
        if following and unicodedata.combining(following):
            cut -= 1
            continue
        if following and following in "\u200c\u200d\ufe0e\ufe0f":
            cut -= 1
            continue
        if following and text[cut - 1] == _LAM and following in _ALEF_FORMS:
            cut -= 1
            continue
        break
    return cut


def shorten_reason(text: str, limit: int = REASON_LIMIT) -> str:
    """يقصّ سبباً طويلاً عند حدّ كلمة، بلا حرف مكسور، ويقول إنه مقصوص.

    الأسباب في هذا التطبيق نصوص نظام تحمل المسار الكامل: مسار عربي عميق يبلغ
    300 حرف فعلاً (قيس: 8 مجلدات ← 304، وسبب اللون المركّب ← 409)، فالقصّ
    ليس نظرياً. والقطع في منتصف كلمة أو بين لام وألفها يُظهر حرفاً مكسوراً،
    وهو أسوأ من سبب مختصر: من يقرأ السجل بعد شهور يحكم على السبب لا على القصّ.
    """
    if len(text) <= limit:
        return text
    cut = _cut_safe(text, limit)
    # حدّ كلمة: آخر مسافة قبل موضع القطع، ما لم تُذهب معظم السبب.
    space = text.rfind(" ", 0, cut)
    if space >= cut // 2:
        cut = space
    return text[:cut].rstrip() + "…"


def failure_record(error: BaseException) -> str:
    """ما يُكتب في السجل عن فشل: نوعه ونصّه، لا نصّه وحده.

    النوع هو ما يجعل الجملة العامة قابلة للتشخيص: نوع جديد في السجل يعني
    حالة ناقصة في ``describe_io_error``، لا حادثة فردية - ولولا كتابته لكان
    كل خطأ جديد يصل إلى الشاشة بالجملة نفسها ولا يعلم أحد أن نوعاً جديداً
    وُلد.
    """
    return f"{type(error).__name__}: {error}"


def _is_readonly_index(error: sqlite3.DatabaseError) -> bool:
    """هل رُفضت الكتابة لأن ملف الفهرس للقراءة فقط؟

    وهذا ليس تلفاً: الملف سليم ويُقرأ. نقلُه جانباً يمحو فهرساً سليماً، ورفعُ
    الخطأ يمنع التطبيق من الفتح — وهو الحال الوحيد الذي لا يقول فيه البرنامج
    شيئاً (نسخة ويندوز بلا نافذة أوامر).
    """
    message = str(error).lower()
    return "readonly" in message or "read-only" in message


def _is_corrupt_index(error: sqlite3.DatabaseError) -> bool:
    """هل يعني الخطأ أن ملف الفهرس تالف، لا أنه مقفول أو مرفوض لسبب عارض؟

    ``DatabaseError`` أبو ``OperationalError`` («database is locked»، والقرص
    الممتلئ) و``IntegrityError``، وتلك أحوال لا تلف: نقل الملف جانباً بسببها
    يمحو فهرساً سليماً، فيفقد المستخدم تعديلاته بلا سبب.
    """
    return not isinstance(
        error,
        (
            sqlite3.OperationalError,
            sqlite3.IntegrityError,
            sqlite3.ProgrammingError,
        ),
    )


@dataclass
class ImportReport:
    """نتيجة استيراد مجلد: ما أُضيف، وما تُخطّي لأنه موجود، وما فشل."""

    added: int = 0
    skipped: int = 0
    failed: int = 0
    # سبب أول فشل، بلغة المستخدم: الرسالة العددية وحدها لا تقول ما يفعل.
    failure: str = ""
    # اسم أول ملف فشل: العدد والسبب لا يدلّان على أي صورة، فيبقى صاحبها
    # يجرّب المجلد كله ليعرف أيّها.
    failure_name: str = ""
    # كم صورة في المجلد كله، ليُقال بعد الإيقاف "بعد 3 من 40" لا "أُوقف" فقط.
    # صفر يعني أن العدد غير معروف، لأن المشي نفسه أُلغي.
    planned: int = 0
    cancelled: bool = False
    # قرص ممتلئ: التوقّف عند أول فشل بدل تجربة كل صورة تالية على القرص نفسه
    disk_full: bool = False
    target: str = ""
    # صيغ صور وجدها المشي ولم يقرأها البرنامج: {".heic": 300}. تُميَّز عن
    # الملفات التي ليست صوراً أصلاً (نص، فيديو) فلا تُذكر في الرسالة.
    unsupported: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return self.added + self.skipped + self.failed


@dataclass
class TrashReport:
    """نتيجة حذف مجموعة إلى السلة: ما نُقل فعلاً، وما فشل، وهل أُوقف."""

    trashed: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    planned: int = 0
    cancelled: bool = False
    done: list[Entry] = field(default_factory=list)
    # صور ذهب ملفها قبل النقل: لا شيء يُنقل إلى السلة، فتُتخطّى وتُسمّى بغيابها
    # ولا تُعدّ فاشلة — «تعذّرت» توحي بمحاولة وقعت على ملف.
    gone: list[Entry] = field(default_factory=list)


@dataclass
class RotateReport:
    """نتيجة تدوير مجموعة: ما دُوّر فعلاً، وما فشل، وهل أُوقف."""

    rotated: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    planned: int = 0
    cancelled: bool = False
    done: list[Entry] = field(default_factory=list)


@dataclass
class GroupVerdict:
    """حكم البصمة الكاملة على مجموعة: تطابقت، أو لماذا لم تتطابق.

    المسار الذي تعذّرت قراءته ليس "مختلفاً": الأول يعني أننا لم نفحصه،
    والثاني يعني أننا فحصنا ووجدنا اختلافاً. الخلط بينهما يجعل التطبيق يقول
    "لا نسخ متطابقة" وقد ترك ملفات لم يقرأها.
    """

    ok: bool = False
    unreadable: list[str] = field(default_factory=list)
    differing: list[str] = field(default_factory=list)
    # البصمة الكاملة لكل مسار، وحالة الملف (الحجم والتعديل) لحظة قراءته.
    # تُحفظ حتى لا يُعاد قراءة ملف لم يتغيّر عند النقل بعد المراجعة.
    digests: dict[str, str] = field(default_factory=dict)
    stamps: dict[str, tuple[int, int]] = field(default_factory=dict)

    @property
    def problems(self) -> list[str]:
        return self.unreadable + self.differing


class GroupRefused(ValueError, UserFacingError):
    """مجموعة رفضت النقل، ومعها الحكم الذي رفضها.

    الرسالة التي تُقرأ للمستخدم تُبنى من الحكم بأسماء الصور، لا من نص استثناء
    فيه مسارات خام داخل جملة عربية.
    """

    def __init__(self, verdict: GroupVerdict) -> None:
        self.verdict = verdict
        reason = (
            "تعذّرت قراءة بعض الصور"
            if verdict.unreadable
            else "البصمة الكاملة لا تتطابق"
        )
        super().__init__(reason)


class PhotoLeftAtNewPath(OSError, UserFacingError):
    """فشل نقل التصنيف وفشل التراجع معاً: الصورة في مسار والفهرس في آخر.

    التراجع يُعاد مرة ثانية قبل أن يُرفع هذا: لا يُقال للمستخدم «تعذّر» قبل
    أن تُكتب الحقيقة الواقعة على القرص. نصه جملة عربية كاملة، ويرث
    ``UserFacingError`` فيمرّ كما هو بلا جملة عامة مكانه.
    """


@dataclass
class TrashEmptyReport:
    """نتيجة تفريغ السلة: ما حُذف نهائياً، وما فشل، وهل أُوقف في منتصفه."""

    deleted: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    planned: int = 0
    cancelled: bool = False


@dataclass
class DateReport:
    """نتيجة تصحيح تاريخ مجموعة: ما تغيّر فعلاً، وما لم يكن ليتغيّر، وما فشل.

    ``gone`` منفصل عن ``skipped``: «بلا تاريخ في بياناتها» سببٌ يُبحث عنه في
    الصورة، وملفٌ ذهب ليس كذلك — نسبةُ الغياب إلى غياب البيانات تجعل صاحبه
    يفتح صورةً ليست على القرص.
    """

    planned: int = 0
    changed: int = 0
    # لا تاريخ في المصدر المطلوب (اسم، أو بيانات صورة، أو وقت ملف): تُترك
    # كما هي وتُعدّ، ولا تُكتب بقيمة مخترعة
    skipped: int = 0
    # تاريخها هو المطلوب: لم تتغيّر، ولا تُعدّ متغيّرة
    unchanged: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    done: list[Entry] = field(default_factory=list)
    # صور ذهب ملفها قبل العمل: لا يُقرأ لها تاريخ من بياناتها ولا من وقت
    # ملفها، فتُتخطّى وتُسمّى بغيابها لا بغياب البيانات.
    gone: list[Entry] = field(default_factory=list)


@dataclass
class ExportReport:
    """نتيجة تصدير مجموعة: ما كُتب، وما فشل وسببه، وهل أُوقف في منتصفه."""

    written: int = 0
    failed: int = 0
    failure: str = ""
    failure_name: str = ""
    planned: int = 0
    cancelled: bool = False
    # الصورة تُكتب وبياناتها الوصفية لا: نقص لا يراه المستخدم إلا في برنامج
    # آخر، بعد أن يكون الملف قد انتقل. يُعدّ ويُسمّى سببه.
    exif_lost: int = 0
    exif_note: str = ""
    # أسماء الملفات التي أُضيف لها رقم لأن الاسم كان مشغولاً: المستخدم يبحث
    # عن «IMG_0002.jpg» فيجد «IMG_0002_2.jpg»، فلا بد أن يُقال.
    renamed: list[str] = field(default_factory=list)


class Library:
    """تدير صور مجلد Data وفهرسها في library.db."""

    def __init__(
        self,
        root: Path = BASE_DIR,
        *,
        scan_now: bool = True,
        timeout: float = 10.0,
    ) -> None:
        self.root = Path(root)
        # مهلة قفل الفهرس: 10 ثوانٍ مناسبة للكتابة أثناء العمل، لكن الإقلاع
        # يحتاج مهلة قصيرة حتى لا تتجمد النافذة قبل أن تقول ما حدث.
        self.timeout = timeout
        self.data_dir = self.root / "Data"
        # النسخ المصدَّرة تُكتب خارج Data، بجوارها لا داخلها، حتى لا تصير صورة
        # جديدة في المكتبة كلما صدّر المستخدم صورة.
        self.edited_dir = self.root / "Edited"
        self.thumbs_dir = self.root / "Thumbnails"
        self.preview_dir = self.thumbs_dir / ".preview"
        self.db_file = self.root / "library.db"
        self.backups_dir = self.root / "backups"
        self.trash_dir = self.root / "Trash"
        self.legacy_file = self.root / "library.json"

        # كل سجل تقرأه الشاشات من هنا، لا من SQL. وهذا صحيح فقط لأن عملية
        # واحدة تكتب في المكتبة: لا ثاني يضيف أو يحذف صفاً في هذا الملف، ولو
        # أُزيل قفل النسخة الواحدة (SingleInstance) لصار كل مسار كتابة هنا
        # يقرأ حالة قديمة ويكتب فوقها، ولا شيء في هذا الملف يكشف ذلك.
        self.entries: _EntryMap = _EntryMap(self)
        self.duplicate_groups: list[list[str]] = []
        # الحالة تُقرأ من القرص الآن لا بعد أول فحص: من يبني المكتبة
        # بـ scan_now=False (الإقلاع) يحتاج أن يعرف فوراً أن المجلد غائب.
        self.data_available = self.data_dir.is_dir()
        self.network_share = is_network_path(self.root)
        self.notices: list[str] = []
        # فشل حفظ فهرس التكرار يُقال مرة واحدة، لا في كل تغيير (انظر _save_groups)
        self._groups_notice_said = False
        # تقرير الفهرس التالف: حالة تُقرأ عند كل رسم، لا رسالة في طابور
        # يمحوها أول بناء لشريط التحذيرات.
        self.corrupt_index_notice: str | None = None
        # فهرس لا يمكن الكتابة عليه: المكتبة تُقرأ وتُعرض، ولا تُغيَّر. العلم
        # يقرأه الباب قبل أن يحاول، فلا يفشل فعلٌ واحد واحداً برسالة إنجليزية.
        self.read_only = False
        # نتيجة عدّ خلاف تاريخ الاسم وبيانات الصورة، تُحسب مرة عند الطلب
        self._date_disagreements: tuple[int, int] | None = None
        # تقدّم حساب بصمات الألوان: (تم، الكل) أثناء العمل، وNone بعده.
        self.colour_backfill: tuple[int, int] | None = None
        # ذاكرة مسارات نتيجة البحث الأخيرة: المسح الكامل يُدفع مرة واحدة،
        # والصفحات التالية والرسم المتكرر يقرآن منها. تُبطَل بأي تغيير في
        # الفهرس لأن total_changes يزيد مع كل كتابة.
        self._filtered_cache: tuple[tuple, tuple[int, int], list[str]] | None = None
        self._dirs: list[str] = []
        self._conn: sqlite3.Connection | None = None
        # sqlite3 يرفض استخدام اتصال من خيط غير الذي أنشأه، وخيط المصغرات
        # وخيط المسح يحتاجان الفهرس. لكل خيط اتصاله، والملف واحد في WAL.
        self._local = threading.local()
        self._conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        # نصيب الاتصالات المغلقة من العدّ: يُجمَّد عند الإغلاق، فالنسخة لا تنقص
        # أبداً. مجموع الاتصالات المفتوحة وحده كان ينقص عند إغلاق اتصال، وقد
        # يستقر على قيمة سابقة فيمرّ تغيير بلا إبطال.
        self._closed_changes = 0
        # مخزن «بلا مصغرة»: (النسخة التي حُسب عندها، المسارات). مفتاحه
        # write_version لا الوقت، ولا يُبطل من كل موضع نداء.
        self._missing_thumbs: tuple[int, list[str]] | None = None
        # هل يستطيع SQLite بناء فهرس البحث، وهل بُني كاملاً؟ يُقرأ من القرص
        # عند الفتح، فمكتبة قديمة تُفتح وتُبحث قبل أن يُبنى.
        self._search_available = False
        self._search_ready = False
        # نتيجة آخر فحص، ليقرأها من يعرض للمستخدم ما تُخطّي.
        self.last_scan: ScanReport | None = None
        # آخر إعادة تسمية تصنيف: تقريرها يُقرأ بعد النداء (كم انتقل، وكم كان منتقلاً)
        self.last_rename: RenameReport | None = None

        self._open()
        self.duplicate_groups = self._load_groups()
        # في وضع القراءة فقط لا يُكتب شيء عند الإقلاع: لا ختم مجموعات قديمة،
        # ولا استئناف حذف منقطع، ولا إنهاء نقل إلى السلة. ما لم يقع يُقال في
        # إشعار الفتح، فلا يظنّ صاحبه أن عملاً جرى.
        if not self.read_only:
            self.stamp_legacy_groups()
            self._report_interrupted_purge()
            self._finish_interrupted_trash()
        if self.network_share:
            self.notices.append(
                "المكتبة على مشاركة شبكية. فهرس SQLite على مشاركة شبكة قد "
                "يتلف بصمت عند انقطاع الاتصال؛ يُفضَّل مجلد محلي."
            )
        if scan_now:
            self.scan()

    # -- استيراد مجلد ------------------------------------------------------

    def import_folder(
        self,
        source: Path,
        *,
        category: str | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        counting: Callable[[int], None] | None = None,
        allow_own_folder: bool = False,
    ) -> ImportReport:
        """يستورد مجلداً كاملاً بمجلداته الفرعية إلى المكتبة.

        القواعد، وكلها من عطل حقيقي متوقع:
        - الشجرة تُنسخ كما هي: مجلد المصدر يصبح تصنيفاً، وما تحته يحتفظ بمساره،
          فلا يسأل المستخدم عن كل مجلد فرعي على حدة.
        - لا تُستورد صورة موجودة: البصمة تُقارن بالفهرس قبل النسخ، فالتشغيل
          الثاني يضيف الجديد فقط ويقول كم تُخطّي.
        - مجلد المكتبة نفسه لا يُستورد أبداً، ولو اختار المستخدم مجلداً أعلى
          يحتويه: Data وThumbnails وEdited وTrash تُستثنى ملفاً ملفاً.
        - ``allow_own_folder``: مجلد المكتبة نفسه، حين يختاره المستخدم ليدخل
          صوره التي فيه. الصور تُنسخ إلى Data، ولا يُنسخ مجلد البرنامج نفسه.
        - فشل صورة واحدة يُسجَّل ولا يوقف الباقي، والإلغاء يقع بين ملفين.
        - صيغة صورة لا يقرأها البرنامج (HEIC مثلاً) تُعدّ وتُسمّى في النتيجة،
          فمجلد كله بهذه الصيغة كان يقول "لم تُضف صور" بلا سبب.
        """
        self._refuse_when_read_only()
        source = Path(source).resolve()
        root = self.root.resolve()
        data_root = self.data_dir.resolve()
        if not allow_own_folder and (source == root or source.is_relative_to(data_root)):
            raise UserFacingValueError("هذا المجلد داخل مكتبتك بالفعل، فلا يُستورد مرة ثانية.")
        own = [folder.resolve() for folder in self._own_folders()]
        if any(source == folder or source.is_relative_to(folder) for folder in own):
            raise UserFacingValueError("هذا مجلد يكتبه البرنامج بنفسه، لا مجلد صور.")

        base = (category or source.name).strip("/")
        if allow_own_folder and source == root and not category:
            # مجلد المكتبة نفسه: التصنيف لا يحمل اسم المجلد وإلا صار Data/اسم/اسم
            base = ""
        report = ImportReport(target=base)
        pairs, unsupported = self._collect_import_files(
            source, should_stop=should_stop, counting=counting
        )
        report.unsupported = unsupported
        if should_stop is not None and should_stop():
            report.cancelled = True
        self._import_pairs(pairs, base, report, progress=progress, should_stop=should_stop)
        return report

    def import_files(
        self,
        paths: list[Path],
        *,
        category: str | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> ImportReport:
        """يضيف عدة ملفات مختارة معاً، بقواعد الاستيراد نفسها.

        الاختيار المتعدد في منتقي الملفات كان يُسقط كل ما بعد الأول، فيضيف
        المستخدم صوره واحدة واحدة. هذا المسار يعطي كل ملف ما تعطيه إضافة
        الصورة الواحدة - نسخة في Data وسجل في الفهرس - ويتخطّى الموجود
        بالبصمة، ويقول في النهاية ما جرى.
        """
        self._refuse_when_read_only()
        base = (category or "").strip("/")
        report = ImportReport(target=base)
        pairs: list[tuple[Path, Path]] = []
        unsupported: dict[str, int] = {}
        for path in paths:
            path = Path(path)
            suffix = path.suffix.lower()
            if suffix not in IMAGE_EXTENSIONS:
                if _looks_like_photo(suffix):
                    unsupported[suffix] = unsupported.get(suffix, 0) + 1
                continue
            pairs.append((path, Path(path.name)))
        report.unsupported = unsupported
        self._import_pairs(pairs, base, report, progress=progress, should_stop=should_stop)
        return report

    def _own_folders(self) -> tuple[Path, Path, Path, Path]:
        """مجلدات البرنامج داخل المكتبة: لا تُستورد أبداً ولا تُعدّ صوراً."""
        return (self.data_dir, self.thumbs_dir, self.edited_dir, self.trash_dir)

    def _collect_import_files(
        self,
        source: Path,
        *,
        should_stop: Callable[[], bool] | None = None,
        counting: Callable[[int], None] | None = None,
    ) -> tuple[list[tuple[Path, Path]], dict[str, int]]:
        """يمشي في شجرة المصدر: أزواج (المصدر، المسار داخل Data)، وصيغ لم تُقرأ.

        العدّاد أثناء المشي: المشي نفسه قد يطول على شجرة كبيرة، فالرقم يتحرك
        من أول لحظة بدل أن يقف العرض على "جارٍ الفحص" بلا نهاية.
        """
        pairs: list[tuple[Path, Path]] = []
        unsupported: dict[str, int] = {}
        own = [folder.resolve() for folder in self._own_folders()]
        for path in sorted(source.rglob("*")):
            if should_stop is not None and should_stop():
                break
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix not in IMAGE_EXTENSIONS:
                if _looks_like_photo(suffix):
                    unsupported[suffix] = unsupported.get(suffix, 0) + 1
                continue
            resolved = path.resolve()
            if any(resolved.is_relative_to(folder) for folder in own):
                # مكتبة البرنامج نفسها داخل المجلد المختار: لا تُستورد.
                continue
            pairs.append((path, path.relative_to(source)))
            if counting is not None and len(pairs) % 25 == 0:
                counting(len(pairs))
        if counting is not None:
            counting(len(pairs))
        return pairs, unsupported

    def _import_pairs(
        self,
        pairs: list[tuple[Path, Path]],
        base: str,
        report: ImportReport,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        """ينسخ الأزواج إلى Data ويسجّلها، ويكتب في التقرير ما جرى لكل ملف."""
        # صفٌّ ملفه غائب (status='missing') ليس صورة موجودة. الفهرس نفسه يَعِد
        # بأن الصفّ يبقى ببياناته حتى يعود الملف، والاستيراد هو الطريق الطبيعي
        # لعودته. عدّه موجوداً كان يجعل الاستيراد يقول «تُخطّي، موجودة بالفعل»
        # ولا يعيد شيئاً: قيس في مسبار 14:02 - حُذف ملف من Data، فصار الصفّ
        # missing، ثم أُعيد استيراد مجلده فأضاف 0 وتخطّى 2، والملف ما زال
        # غائباً. المسار الآخر لعودة الملف (نسخه بيد المستخدم) غير موجود في
        # التطبيق أصلاً.
        # ولا يُستبعد المحذوف إلى السلة: ملفه في السلة فعلاً، فهو موجود.
        known = {
            row["content_hash"]
            for row in self.conn.execute(
                "SELECT content_hash FROM items"
                " WHERE content_hash IS NOT NULL AND status <> 'missing'"
            )
        }
        total = len(pairs)
        report.planned = 0 if report.cancelled else total
        # مسار النسخة الجارية لكل زوج: النسخة نصف المكتوبة تُنحّى إذا فشل
        # الزوج، والقرار هنا لا في داخل الإجراء لأن العقد في ``run_batch``.
        in_flight: dict[tuple[Path, Path], Path] = {}

        def import_one(pair: tuple[Path, Path]) -> None:
            path, rel = pair
            digest = file_hash(path)
            if digest is not None and digest in known:
                report.skipped += 1
                return

            destination = self.data_dir / base / rel
            counter = 2
            while destination.exists():
                destination = destination.with_name(
                    f"{destination.stem}_{counter}{destination.suffix}"
                )
                counter += 1
            in_flight[pair] = destination
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            stat = destination.stat()
            parts = parse_timestamp_parts(destination.stem)
            if parts is None:
                # اسم بلا تاريخ: آخر ملاذ وقت النسخ، وهو تاريخ مُخمَّن وساعته
                # ليست ساعة تصوير. يُقال ذلك في العمود كما يُقال في الفحص،
                # وإلا نُسب تاريخ النسخ إلى الاسم واختفى من شريحة «مخمَّن».
                date, time_known = datetime.fromtimestamp(stat.st_mtime), False
                date_source = "mtime"
            else:
                date, time_known = parts
                date_source = "name"
            rel_path = destination.relative_to(self.data_dir).as_posix()
            # المسار كان لصورة غائبة: الملف الوافد صورة أخرى، فما يخصّ القديمة
            # يُصفَّر أولاً. وإن كان المحتوى نفسه (الصورة عادت) فما يخصّها يبقى.
            row_before = self.row(rel_path)
            if (
                row_before is not None
                and row_before["content_hash"] != (digest or file_hash(destination))
            ):
                self._forget_the_old_file(rel_path)
            self._insert_entry(
                rel_path,
                default_name(destination, date),
                date,
                content_hash=digest or file_hash(destination),
                size=stat.st_size,
                mtime=stat.st_mtime,
                time_known=time_known,
                date_source=date_source,
                # لا تُحسب هنا: البصمة تُقرأ من المصغرة (colour_source_path)،
                # والمصغرة تُصنع بعد الإضافة بقليل. حسابها الآن من الأصل
                # يخزّن بصمة من مصدر آخر تفترق 5.1 وسيطاً عن الباقي.
            )
            self.conn.commit()
            # والذاكرة تتبع الفهرس: الصفّ كُتب للتوّ، والخريطة كانت تحمل نسخة
            # الصورة القديمة (غائبة، ببصمتها) فتبقى الصورة الجديدة غائبة في
            # الشاشة حتى أول فحص.
            row_now = self.row(rel_path)
            if row_now is not None:
                dict.__setitem__(
                    self.entries, rel_path, self.entry_from_row(row_now)
                )
            if digest is not None:
                known.add(digest)
            folder_key = folder_of(rel_path)
            if folder_key and folder_key not in self._dirs:
                self._dirs = sorted([*self._dirs, folder_key])
            report.added += 1
        for index, pair in enumerate(pairs):
            if should_stop is not None and should_stop():
                report.cancelled = True
                break
            if progress is not None:
                progress(index, total, pair[0].name)
            run = run_batch([pair], import_one)
            if not run.failures:
                in_flight.pop(pair, None)
                continue
            failure = run.failures[0]
            destination = in_flight.pop(pair, None)
            if destination is not None:
                # نسخة نصف مكتوبة لا تُترك في Data: ملف بلا سجل في الفهرس
                # يظهر لاحقاً كصورة تالفة بلا سبب معروف.
                with contextlib.suppress(OSError):
                    destination.unlink(missing_ok=True)
            if not report.failure:
                report.failure = failure.reason
                report.failure_name = pair[0].name
            report.failed += 1
            if is_disk_full(failure.error):
                # بقية الصور ستلقى القرص نفسه: الاستمرار يعني انتظاراً بلا
                # فائدة ورسالة واحدة في النهاية. يقف ويقول.
                report.disk_full = True
                break


        if progress is not None:
            progress(total, total, "")
    # -- الفهرس -----------------------------------------------------------

    @property
    def write_version(self) -> int:
        """كم صفّاً تغيّر منذ فتح المكتبة، مجموعاً على كل اتصال مفتوح.

        مفتاح مخزن محسوب، لا إبطالاً يُنسى: SQLite يعدّ التغييرات بنفسه
        (``total_changes``)، فكل كتابة من أي مسار ومن أي كود لاحق تُحرّكه -
        بما فيها كتابتان في الثانية نفسها، وهو ما يفوت مفتاحاً مبنياً على
        ``updated_at`` بدقة الثانية (قيس في مسبار 13:24).

        ولا يُعتمد على عمود: أي جدول تغيّر يُحرّكه، وهو أوسع من اللازم عن
        عمد - مخزن يخطئ في الإبطال يخدم رقماً قديماً، ومخزن يُبطل أكثر من
        اللازم يخسر ثانية من الحساب.
        """
        with self._conns_lock:
            connections = list(self._conns)
            closed = self._closed_changes
        return closed + sum(connection.total_changes for connection in connections)

    def _connect(self) -> sqlite3.Connection:
        """اتصال جديد لنفس الملف، بإعدادات WAL نفسها، مسجّل حتى يُغلق معنا."""
        conn = sqlite3.connect(self.db_file, timeout=self.timeout)
        with self._conns_lock:
            self._conns.append(conn)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        # INSERT OR REPLACE يحذف الصف القديم قبل كتابة الجديد، وحذفه لا يشغّل
        # مشغّل الحذف ما لم تُفعّل المشغّلات المتسلسلة، فيبقى في فهرس البحث صف
        # ميت يحمل رقم الصف القديم، وSQLite يعيد استخدام الأرقام فيطابق صورة
        # أخرى لاحقاً. مفعّلة هنا حتى يبقى الفهرس مطابقاً للجدول في كل كتابة.
        conn.execute("PRAGMA recursive_triggers=ON")
        return conn

    def _open(self) -> None:
        fresh = not self.db_file.exists()
        try:
            self._prepare(self._connect())
        except sqlite3.DatabaseError as error:
            if _is_readonly_index(error):
                self._open_read_only()
                return
            if not _is_corrupt_index(error):
                self._drop_connections()
                raise
            self._set_aside_broken_index(error)
            fresh = True
            self._prepare(self._connect())
        if fresh:
            self._migrate_legacy()

    def _refuse_when_read_only(self) -> None:
        """يمنع الكتابة حين يكون الفهرس غير قابل للكتابة، بجملة واحدة عربية.

        الأفعال تُمنع قبل أن تحاول، لا واحداً واحداً برسالة إنجليزية من
        SQLite. والقراءة تبقى: المكتبة تُعرض وتُبحث وتُصدَّر.
        """
        if not self.read_only:
            return
        raise UserFacingError(
            "المكتبة مفتوحة للعرض فقط: فهرسها غير قابل للكتابة، فلا يُحفظ "
            "تغيير. ابنِ فهرساً جديداً فوق الصور نفسها من الإعدادات. وإن كان "
            "المجلد نفسه لا يُكتب فيه، فانسخ مجلد المكتبة بنفسك إلى مجلد يُكتب "
            "فيه ثم اختره من الإعدادات."
        )

    def _open_read_only(self) -> None:
        """يفتح المكتبة للعرض حين يكون فهرسها غير قابل للكتابة.

        الفهرس سليم ويُقرأ، ورفض الفتح هو الحال الوحيد الذي لا يقول فيه
        البرنامج شيئاً. فتُفتح المكتبة للعرض، ويُقال في جملة واحدة ما الخطأ
        وما معناه، ويُقرأ العلم ``read_only`` فيمنع الأفعال قبل أن تحاول.
        """
        self._drop_connections()
        conn = sqlite3.connect(
            f"file:{self.db_file.as_posix()}?mode=ro", uri=True, timeout=self.timeout
        )
        with self._conns_lock:
            self._conns.append(conn)
        conn.row_factory = sqlite3.Row
        self._conn = conn
        self._local.conn = conn
        self.read_only = True
        # ما يُقرأ من الفهرس يُقرأ: هل يستطيع SQLite بناء فهرس البحث، وهل بُني.
        try:
            self._search_available = True
            self._search_ready = self._meta(_SEARCH_META) == _SEARCH_READY
        except sqlite3.Error:
            self._search_available = False
            self._search_ready = False
        self.notices.append(READ_ONLY_NOTICE)

    def rebuild_index_here(self) -> int:
        """يبني فهرساً جديداً فوق الصور نفسها، حين يكون المجلد قابلاً للكتابة.

        الطريق الأول للخروج من حالة القراءة فقط: الفهرس القديم يُنقل جانباً
        باسم يحمل وقته (لا يُحذف)، ويُبنى فهرس جديد من ملفات الصور. يُرفع
        ``UserFacingError`` برسالة عربية إن كان المجلد نفسه غير قابل للكتابة —
        وحينها الطريق الثاني هو نسخ المكتبة إلى مجلد يُكتب فيه.
        """
        if not self.read_only:
            return 0
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.root / f"library-readonly-{stamp}.db"
        self._drop_connections()
        try:
            self.db_file.replace(target)
        except OSError as error:
            raise UserFacingError(
                f"تعذّر بناء فهرس جديد: المجلد نفسه لا يُكتب فيه ({describe_io_error(error)}). "
                "انسخ مجلد المكتبة بنفسك إلى قرص أو مجلد يُكتب فيه، ثم اختره "
                "من الإعدادات."
            ) from None
        self.read_only = False
        self._open()
        # الفهرس الجديد فارغ، والصور على القرص: يُفحص الآن، وإلا عرضت المكتبة
        # صفراً بعد أن وُعد صاحبها بفهرس جديد فوق صوره.
        self.rescan_from_disk()
        return len(self.all_entries())

    def copy_to(
        self,
        destination: Path,
        progress=None,
        should_stop=None,
    ) -> dict:
        """ينسخ المكتبة إلى مجلد آخر فتُفتح منه للكتابة.

        الطريق الثاني للخروج من حالة «للقراءة فقط» (الأول ``rebuild_index_here``)،
        وهو نسخة احتياطية في الحالات العادية. يُنسخ ما لا يُعاد صنعه: الصور
        (Data)، والنسخ المعدّلة (Edited)، والسلة (Trash)، والفهرس نفسه. والفهرس
        يُنسخ بـ``backup`` لا بنسخ الملف وهو مفتوح: نسخ ملف قاعدة مفتوحة ينتج
        نسخة قد تكون نصف كتابة.

        ولا تُنسخ المصغرات: مشتقة من الصور وتُبنى عند أول عرض، ونسخها يضاعف
        حجم النسخة بلا معلومة واحدة جديدة. وهذا مذكور في الجملة التي يقرأها
        صاحب المكتبة، لا مخفيّاً.

        ويعيد تقريراً بأرقامه الحقيقية: عدد الصور وغيرها، والباي٦ات، والمجلد،
        وما تعذّر (باسمه وسببه)، وهل أُوقف في منتصفه. والجملة تُبنى من هذا
        التقرير (``copy_report_text``) فلا تقول أكثر مما وقع.
        """
        destination = Path(destination).resolve()
        source = self.root.resolve()
        if (
            destination == source
            or source in destination.parents
            or destination in source.parents
        ):
            raise UserFacingError(
                "لا يمكن نسخ المكتبة إلى نفسها ولا إلى مجلد داخل مجلدها ولا "
                "إلى مجلد يحتويها: اختر مجلداً آخر."
            )
        if (destination / self.db_file.name).exists() or (
            destination / self.data_dir.name
        ).exists():
            raise UserFacingError(
                f"المجلد «{destination}» فيه مكتبة بالفعل: اختر مجلداً جديداً "
                "أو فارغاً، فلا يُكتب فوق شيء."
            )
        try:
            destination.mkdir(parents=True, exist_ok=True)
            probe = destination / ".copy-probe"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as error:
            raise UserFacingError(
                f"تعذّر النسخ: {describe_io_error(error, 'المجلد المختار')}."
            ) from None

        plan: list[tuple[Path, Path]] = []
        for name in (self.data_dir.name, self.edited_dir.name, self.trash_dir.name):
            base = self.root / name
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    plan.append((path, Path(name) / path.relative_to(base)))
        if self.legacy_file.is_file():
            plan.append((self.legacy_file, Path(self.legacy_file.name)))

        total = len(plan)
        copied: list[Path] = []
        failures: list[tuple[str, str]] = []
        written = 0
        stopped = False
        for index, (path, rel) in enumerate(plan, start=1):
            if should_stop is not None and should_stop():
                stopped = True
                break
            target = destination / rel
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                written += target.stat().st_size
                copied.append(rel)
            except OSError as error:
                failures.append((rel.as_posix(), describe_io_error(error, str(path))))
            if progress is not None:
                progress(index, total, rel.as_posix())

        db_copied = False
        conn = self._conn
        if not stopped and conn is not None:
            try:
                target_conn = sqlite3.connect(destination / self.db_file.name)
                try:
                    conn.backup(target_conn)
                finally:
                    target_conn.close()
                db_copied = True
                # المؤشرات المشتقة تُصفَّر في النسخة: ملفات المصغرات لم تُنسخ،
                # ومؤشر يقول «لها مصغرة» في نسخة بلا ملف يُبقي الشبكة فارغة
                # إلى الأبد، لأن `next_missing_thumbs` لا يعيد صفّاً مؤشَّراً.
                # قيس (02:20): النسخة 0 ملف مصغرة، و5 مؤشرات، والمطلوب للبناء
                # 0. فتصفيرها هو ما يجعل جملة «تُبنى عند أول عرض» صحيحة.
                target_conn = sqlite3.connect(destination / self.db_file.name)
                try:
                    target_conn.execute(
                        "UPDATE items SET thumb = NULL, card = NULL, fit = NULL,"
                        " thumb_stamp = NULL"
                    )
                    target_conn.commit()
                finally:
                    target_conn.close()
            except sqlite3.Error:
                # الصور نسخة صالحة بلا فهرس: تُفتح ويُبنى فهرسها من الصور.
                db_copied = False

        photos = sum(
            1
            for rel in copied
            if rel.parts[0] == self.data_dir.name
            and rel.suffix.lower() in IMAGE_EXTENSIONS
        )
        return {
            "destination": str(destination),
            "photos": photos,
            "other_files": len(copied) - photos,
            "bytes": written,
            "total_files": total,
            "stopped": stopped,
            "failures": failures,
            "db_copied": db_copied,
            "skipped": [
                name
                for name in (self.thumbs_dir.name,)
                if (self.root / name).is_dir()
            ],
        }

    def _prepare(self, conn: sqlite3.Connection) -> None:
        """يهيّئ الاتصال: الجداول، والأعمدة الجديدة، وفهرس البحث."""
        self._conn = conn
        self._local.conn = conn
        conn.executescript(_SCHEMA_TABLES)
        # الأعمدة قبل الفهارس: في قاعدة أُنشئت بنسخة أقدم لا يوجد عمود
        # ``folder``، وفهرس عليه في نصّ المخطّط كان يُسقط الفتح كله بـ
        # «no such column: folder» قبل أن تصل الترقية إلى إضافته.
        self._ensure_columns()
        conn.executescript(_SCHEMA_REST)
        self._migrate_trashed_keys()
        self._search_available = self._init_search(conn)
        self._search_ready = (
            self._search_available and self._meta(_SEARCH_META) == _SEARCH_READY
        )
        conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()

    def _migrate_trashed_keys(self) -> None:
        """ينقل مفتاح كل صفّ في السلة إلى مساره في السلة، مرة واحدة.

        القاعدة التي جاءت من قرار المستخدم: المحذوف ملفه انتقل فعلاً، فمفتاحه
        ينتقل معه. والصفوف القديمة ما زالت تحتلّ مسارات في Data لا تسكنها، فلا
        تُضاف صورة جديدة تصل إلى أحدها. الشرط في الاستعلام نفسه يجعل الترحيل
        مكرّراً بلا ضرر: ما نُقل لا يطابق الشرط في المرة التالية.
        """
        rows = list(
            self.conn.execute(
                "SELECT rel_path, trash_path FROM items"
                " WHERE status = 'trashed' AND trash_path IS NOT NULL"
                " AND rel_path <> trash_path"
            )
        )
        if not rows:
            return
        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        with self.conn:
            for row in rows:
                old_rel = row["rel_path"]
                trash_rel = row["trash_path"]
                if self.conn.execute(
                    "SELECT 1 FROM items WHERE rel_path = ?", (trash_rel,)
                ).fetchone():
                    # مسار السلة مشغول بصفّ آخر: لا يُخمَّن أيّهما، ويبقى
                    # الصفّ كما هو. تقرير السلامة يسمّيه.
                    continue
                self.conn.execute(
                    "UPDATE items SET rel_path = ?, folder = ?, updated_at = ?"
                    " WHERE rel_path = ?",
                    (trash_rel, folder_of(trash_rel), now, old_rel),
                )
                self._carry_failure_records(old_rel, trash_rel)
                # والعضوية في مجموعة تكرار تنتقل مع المفتاح كسجلّي الفشل. كان
                # الترحيل ينقل الصفّ وحده، فتبقى العضوية على مسار Data لا صفّ
                # له ولا ملف: صورة جديدة تصل إلى ذلك المسار ترث مجموعة لا
                # تخصّها، وشاشة التكرارات تعرضها قرينة صورة لم ترها (قيس
                # 00:06). والمسارات الأخرى كلها تنقلها (النقل، والسلة،
                # والاسترجاع، والفحص، وإعادة تسمية التصنيف).
                self.conn.execute(
                    "DELETE FROM duplicate_members WHERE rel_path = ?", (trash_rel,)
                )
                self.conn.execute(
                    "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                    (trash_rel, old_rel),
                )
        self._dirs = sorted(
            row[0] for row in self.conn.execute(
                "SELECT DISTINCT folder FROM items WHERE status = 'ok'"
            )
        )

    def _drop_connections(self) -> None:
        """يغلق كل اتصال مفتوح: ويندوز لا ينقل ملفاً مفتوحاً."""
        with self._conns_lock:
            for conn in self._conns:
                # اتصال أُغلق من خيط آخر أو رفض الإغلاق: لا شيء يُفعل به،
                # والمهم ألا يبقى اتصال مفتوح (ويندوز لا ينقل ملفاً مفتوحاً).
                with contextlib.suppress(sqlite3.Error):
                    conn.close()
            self._conns.clear()
        self._conn = None
        self._local.conn = None

    def _set_aside_broken_index(self, error: sqlite3.DatabaseError) -> None:
        """ينقل فهرساً تالفاً جانباً بدل حذفه، ويقول أين صار.

        في الفهرس ما ليس في الصور: التواريخ المعدّلة، والقص، والتصنيفات، وربط
        التكرارات، وقائمة السلة. لا يُحذف أبداً: يُنقل باسم يحمل وقته، ويُبنى
        فهرس جديد، وتُقرأ الصور من القرص كما هي. ولو تعذّر النقل لا يُبنى فهرس
        فوق التالف، لأن ذلك يمحو فرصة استعادته.

        والنقل نفسه له نقطة التزام واحدة: ملف الفهرس. فملفاه الجانبيان
        (``-wal`` و``-shm``) يُنقلان قبله، ولو فشل أحدهما لم يُنقل شيء يُعوَّض
        عنه؛ ولو فشل هو بعد نجاحهما رُدّا إلى مكانهما. والفرق ليس ترتيباً
        أنيقاً: نصف نقل يُبقي الفهرس في مكان لا يعرفه أحد وملف ``-wal`` يحمل
        أحدث ما كُتب بجانب فهرس جديد.
        """
        self._drop_connections()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.root / f"library-broken-{stamp}.db"
        # ملفات الجانب أولاً، والفهرس آخراً: نقل الفهرس هو نقطة الالتزام.
        # بالترتيب المعاكس كان نصف نقل يقع: الفهرس يُنقل، ثم يفشل ملف `-wal`
        # فيُرفع الخطأ والفهرس قد ذهب - والفتح التالي يجد لا ملف فينشئ فهرساً
        # جديداً وملف `-wal` القديم بجانبه، وهو يحمل ما عدّه SQLite مكتوباً.
        # فالملف الذي لا يُعوَّض يُنقل أخيراً، وما نُقل قبله يُردّ إن فشل.
        sides = [
            (
                self.db_file.with_name(self.db_file.name + suffix),
                target.with_name(target.name + suffix),
            )
            for suffix in ("-wal", "-shm")
        ]
        moved: list[tuple[Path, Path]] = []
        try:
            for side, side_target in sides:
                if side.exists():
                    side.replace(side_target)
                    moved.append((side, side_target))
            self.db_file.replace(target)
        except OSError:
            # لا نُكمل بفهرس جديد فوق ملف لم نستطع نقله: قد يكون سليماً لغيرنا.
            for side, side_target in reversed(moved):
                with contextlib.suppress(OSError):
                    side_target.replace(side)
            raise error from None
        self.corrupt_index_notice = (
            f"{describe_io_error(error)}، فنُقل كما هو إلى {isolate_ltr(target.name)} "
            "ولم يُحذف، وبُني فهرس جديد من ملفات الصور. ما كان في الفهرس وحده "
            "لم يعد معروضاً: التواريخ المعدّلة، والقص، والتصنيفات، وربط "
            "التكرارات، وقائمة السلة؛ وملفات ما كان في السلة باقية في مجلد "
            "Trash. وملفات الصور نفسها لم تُمسّ."
        )

    # -- فهرس البحث -------------------------------------------------------

    def search_index_pending(self) -> bool:
        """هل البحث الآن على الأسماء والمسارات لأن الفهرس لم يجهز بعد؟

        يُقال للمستخدم حين يكون كذلك: نتيجة البحث تختلف قبل بناء الفهرس
        وبعده، فالسكوت عنها يجعل الفرق يبدو عيباً في بحثه لا حالاً عارضة.
        """
        return self._search_available and not self._search_ready

    @property
    def needs_search_index(self) -> bool:
        """هل هناك فهرس بحث يجب بناؤه الآن؟"""
        return self._search_available and not self._search_ready

    def _init_search(self, conn: sqlite3.Connection) -> bool:
        """ينشئ جدول البحث ومشغّلاته، أو يقول إن SQLite هذا لا يدعمهما."""
        try:
            conn.executescript(_FTS_SCHEMA)
            conn.commit()
        except sqlite3.Error:
            return False
        return True

    def ensure_search_index(self) -> int | None:
        """يبني فهرس البحث مرة واحدة، ويعيد عدد الصور المفهرسة.

        البناء داخل معاملة واحدة: انقطاع في منتصفه يترك الفهرس فارغاً كما كان
        والعلم غير مكتوب، فتفتح المكتبة وتُبحث بالمسار القديم في التشغيل التالي
        بدل أن تبقى نصف مفهرسة. يعيد None إذا لم يكن هناك ما يُبنى أو فشل البناء.
        """
        if not self.needs_search_index:
            return None
        conn = self.conn
        try:
            # العلامة أولاً، في معاملة تُثبّتها: انقطاع بعدها يُقرأ في الإقلاع
            # التالي فيُعاد البناء، بدل أن يبقى الفهرس نصف مبني وعلمه «جاهز».
            with conn:
                self._set_meta(_SEARCH_META, _SEARCH_BUILDING)
            with conn:
                # لا أمر 'rebuild': يقرأ عمود التاريخ الخام من الجدول، فيُعيد
                # أجزاء الثانية إلى الفهرس. الإدخال صريح بالمقتطع.
                conn.execute("INSERT INTO items_fts(items_fts) VALUES('delete-all')")
                conn.execute(
                    "INSERT INTO items_fts(rowid, name, rel_path, date)"
                    " SELECT rowid, name, rel_path, substr(date, 1, 16) FROM items"
                )
                count = conn.execute("SELECT count(*) FROM items").fetchone()[0]
                self._set_meta(_SEARCH_META, _SEARCH_READY)
        except sqlite3.Error:
            # فشل البناء لا يوقف البحث: المسار القديم يعمل، والمحاولة تعود في
            # التشغيل التالي لأن العلم لم يُكتب.
            return None
        self._search_ready = True
        # بناء الفهرس ليس حالة قائمة ولا تحذيراً: الإشعار العابر يُطلقه من
        # ناداه (main.py)، وشريط التحذيرات لا يحمل رسالة تُمحى بإعادة رسم.
        return int(count)

    def _ensure_columns(self) -> None:
        """يضيف الأعمدة الجديدة، ويستكمل ما فيها، لقواعد أُنشئت بنسخة أقدم.

        إضافة العمود تُرفَع خطؤها: عمود ناقص يجعل كل استعلام عليه يفشل، فلا
        معنى لمكتبة تُفتح بدونه. وأما تعبئة العمود فخطوة أخرى، ووجود العمود
        ليس دليلاً على أنها وقعت - وهذا كان الخلل: عمود يُضاف ثم تفشل تعبئته
        يبقى موجوداً، فالتشغيل التالي يجد الأعمدة كلها فيمضي، ولا تُعاد التعبئة
        أبداً. فيبقى ``folder`` فارغاً في كل صفّ (الصور كلها في أعلى المكتبة)،
        أو ``date_source`` فارغاً (لا يُعرف من أين جاء تاريخ)، أو ``time_known``
        على قيمته الافتراضية 1 (صورة لا يُعرف وقتها تدّعي أنها في منتصف الليل).
        ولا واحد من هذه الثلاثة يقول للمستخدم إن شيئاً لم يكتمل.

        فلكل خطوة تعبئة علامة في ``meta`` تُكتب مع عملها في معاملة واحدة:
        نجحت الخطوة كُتبت العلامة، وفشلت لم تُكتب، فتُعاد في التشغيل التالي.
        وهذا يصحّ في ``date_source`` و``folder``، لأن كلاً منهما يُشتقّ من
        المسار ولا يمسّ شيئاً كتبه إنسان. وأما ``time_known`` فحكمه مختلف:
        يُنفَّذ مرة واحدة عند إضافة عموده، ثم تُكتب علامته وحدها. لأن تمييز
        «منتصف الليل» عن «وقت مجهول» لا يفرّق بين صفّ قديم جُهل وقته وصفّ
        اختار صاحبه منتصف الليل بنفسه؛ وإعادة الحكم عليهما معاً تصلح واحدة
        وتفسد الأخرى، وبيانات المستخدم لا تُخمَّن مرتين.
        """
        conn = self.conn
        member_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(duplicate_members)")
        }
        for column, kind in (("size", "INTEGER"), ("mtime", "REAL")):
            if column not in member_columns:
                # عمود جديد على جدول قائم: بلا هذا تبقى كل مجموعة موروثة
                # «غير مقيسة» إلى الأبد، أو أسوأ: تُدّعى مطابقة بلا قياس.
                conn.execute(f"ALTER TABLE duplicate_members ADD COLUMN {column} {kind}")
        conn.commit()
        log_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(destructive_log)")
        }
        for column, kind in (("trash_path", "TEXT"), ("path_kind", "TEXT")):
            if column not in log_columns:
                # جدول قائم بلا العمودين: يُضافان فارغين، وصفوفه القديمة تبقى
                # بلا علامة عمداً (قرار 83).
                conn.execute(f"ALTER TABLE destructive_log ADD COLUMN {column} {kind}")
        conn.commit()
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(items)")}
        if "card" not in columns:
            conn.execute("ALTER TABLE items ADD COLUMN card TEXT")
            conn.commit()
        if "fit" not in columns:
            # مصغرة العرض الكاملة باسم يحمل بصمة محتواها: الاسم الثابت كان
            # يعيد الصورة القديمة بعد القصّ.
            conn.execute("ALTER TABLE items ADD COLUMN fit TEXT")
            conn.commit()
        if "angle" not in columns:
            conn.execute("ALTER TABLE items ADD COLUMN angle REAL NOT NULL DEFAULT 0")
            conn.commit()
        if "rotate" not in columns:
            conn.execute("ALTER TABLE items ADD COLUMN rotate INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        if "time_known" not in columns:
            conn.execute(
                "ALTER TABLE items ADD COLUMN time_known INTEGER NOT NULL DEFAULT 1"
            )
            conn.commit()

        def mark_unknown_times() -> None:
            # الصفوف القديمة لا تعرف الفرق بين منتصف الليل ووقت مجهول؛ ما
            # خُزّن على 00:00:00 نعدّه مجهولاً، وهذا أوضح من ادّعاء معرفته.
            self.conn.execute("UPDATE items SET time_known = 0 WHERE date LIKE '% 00:00:00'")

        if "time_known" in columns:
            # العمود موجود من قبل، فتمييزه وقع حين أُضيف. وإعادته الآن تخطئ في
            # صفّ ضبط صاحبه منتصف الليل بيده (has_time_of_day صادق على «00:00»)،
            # ولا شيء يفرّق بينه وبين صفّ قديم جُهل وقته. فيُكتب العلم وحده:
            # الخطأ في صفّ من بيانات المستخدم أسوأ من ادّعاء قديم يظهر على
            # الشاشة («· 00:00») ويستطيع تصحيحه بنفسه.
            self._mark_backfill_done(TIME_KNOWN_META)
        else:
            self._backfill_once(
                TIME_KNOWN_META,
                mark_unknown_times,
                what="تمييز الصور التي لا يُعرف وقتها",
                effect=(
                    "ما خُزّن على منتصف الليل يظهر بوقت معروف، ويُعاد التمييز"
                    " في التشغيل التالي."
                ),
            )

        if "date_source" not in columns:
            # من أين جاء التاريخ: يُضاف فارغاً ثم يُملأ ما يمكن إثباته فقط -
            # تاريخ الاسم. صفّ لا نعرف مصدره يبقى NULL، فلا يُدَّعى عنه شيء.
            conn.execute("ALTER TABLE items ADD COLUMN date_source TEXT")
            conn.commit()

        def record_date_sources() -> None:
            # الصفوف التي عُرف مصدرها لا تُمسّ: إعادة الكتابة كانت تقلب
            # «exif» إلى «name» لو وافق تاريخُ الاسم تاريخَ الصفّ، وهو ما لم
            # يظهر قبل إعادة المحاولة لأن العمود كان جديداً وكل صفوفه NULL.
            rows = list(
                self.conn.execute(
                    "SELECT rel_path, date FROM items WHERE date_source IS NULL"
                )
            )
            for row in rows:
                parts = parse_timestamp_parts(Path(row["rel_path"]).stem)
                if parts is None:
                    continue
                if parts[0].isoformat(sep=" ") != row["date"]:
                    continue
                self.conn.execute(
                    "UPDATE items SET date_source = 'name' WHERE rel_path = ?",
                    (row["rel_path"],),
                )

        self._backfill_once(
            DATE_SOURCE_META,
            record_date_sources,
            what="تسجيل مصدر التواريخ",
            effect="لا يُدَّعى مصدر لا نعرفه، ويُعاد التسجيل في التشغيل التالي.",
        )

        if "colour" not in columns:
            # لا تُحسب هنا: مكتبة فيها آلاف الصور كانت ستُجمّد الإقلاع.
            # العمود يُضاف فارغاً، والحساب يجري في الخلف مرة واحدة.
            conn.execute("ALTER TABLE items ADD COLUMN colour BLOB")
            conn.commit()
        def drop_old_colour_signatures() -> None:
            # البصمة صارت من المصغرة (انظر colour_source_path). بصمة قديمة من
            # الأصل وبصمة جديدة من المصغرة تفترقان 5.1 وسيطاً على شبكة 4x4،
            # أي نصف الحد الافتراضي: خلطهما يجعل نسخة قريبة تبدو بعيدة.
            self.conn.execute("UPDATE items SET colour = NULL")

        self._backfill_once(
            COLOUR_SOURCE_META,
            drop_old_colour_signatures,
            value=COLOUR_SOURCE_THUMB,
            what="إسقاط بصمات اللون القديمة",
            effect=(
                "نسخة قريبة قد تبدو بعيدة حتى تُحسب البصمات من جديد، ويُعاد"
                " الإسقاط في التشغيل التالي."
            ),
        )
        if "thumb_stamp" not in columns:
            # تُضاف فارغة: القيمة تُكتب عند بناء المصغرة التالية، وما لم تُبنَ
            # بعد يبقى NULL ويُعدّه الفحص «لم تُقس» لا «سليم».
            conn.execute("ALTER TABLE items ADD COLUMN thumb_stamp TEXT")
            conn.commit()
        if "folder" not in columns:
            conn.execute("ALTER TABLE items ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
            conn.commit()

        def fill_folders() -> None:
            # الصفوف التي عُبّئت لا تُعاد: التعبئة الكاملة كانت تكتب كل صفّ في
            # المكتبة كلها عند كل محاولة.
            rows = list(
                self.conn.execute(
                    "SELECT rel_path FROM items WHERE folder IS NULL OR folder = ''"
                )
            )
            self.conn.executemany(
                "UPDATE items SET folder = ? WHERE rel_path = ?",
                [(folder_of(row["rel_path"]), row["rel_path"]) for row in rows],
            )

        self._backfill_once(
            FOLDER_META,
            fill_folders,
            what="تعبئة مجلدات الصور",
            effect="الصور تظهر في أعلى المكتبة بدل مجلداتها، ويُعاد في التشغيل التالي.",
        )

    def _mark_backfill_done(self, flag: str) -> None:
        """يكتب علامة خطوة تعبئة لم يبقَ لها عمل: وقعت في تشغيل سابق."""
        with self.conn:
            self._set_meta(flag, "done")

    def _backfill_once(
        self,
        flag: str,
        work: Callable[[], None],
        *,
        what: str,
        effect: str,
        value: str = "done",
    ) -> bool:
        """ينفّذ خطوة تعبئة مرة واحدة، وعلامتها تُكتب مع عملها في معاملة واحدة.

        ``what`` اسم الخطوة في جملة «تعذّر ...»، و``effect`` ما يراه المستخدم
        حين تفشل. ويعيد True إذا كانت الخطوة منتهية، سواء وقعت الآن أو وقعت
        في تشغيل سابق.

        والفشل لا يُسقط الفتح: المكتبة تعمل بعمود لم تُعبَّأ، وصورها في مكانها.
        وأما علامة لا تُكتب مع العمل فهي أسوأ من لا علامة، لأنها تقول «تمّ» عن
        عمل لم يقع.
        """
        if self._meta(flag) == value:
            return True
        try:
            with self.conn:
                work()
                self._set_meta(flag, value)
        except sqlite3.Error as error:
            self.notices.append(f"تعذّر {what}: {describe_io_error(error)}. {effect}")
            return False
        return True

    def _fill_colour_from(
        self, rel_path: str, source: Path, *, replace: bool = False
    ) -> None:
        """يحفظ بصمة اللون من ملف المصغرة، ولا يمحو بصمة قائمة إلا بـreplace.

        صورة أُضيفت الآن صُنعت مصغرتها قبل أن تمرّ على الحساب الخلفي: تُحسب
        بصمتها من مصغرتها فوراً، فلا تبقى «لم تُحسب بعد» على صورة جديدة.
        والقصّ يغيّر المصغرة، فيتبعها التوقيع: البصمة تصف ما يراه.
        """
        row = self.conn.execute(
            "SELECT colour FROM items WHERE rel_path = ?", (rel_path,)
        ).fetchone()
        if row is None or (row["colour"] is not None and not replace):
            return
        signature, error = colour_signature_with_reason(
            source, self.colour_grid()
        )
        if signature is None:
            # مصغرة كُتبت للتوّ ولا تُفكّ: تُسجَّل بالسبب بدل أن تختفي بصمت،
            # والمرور الخلفي يعيد المحاولة من الأصل.
            self.record_colour_failure(rel_path, error)
            return
        self.clear_colour_failure(rel_path)
        self.conn.execute(
            "UPDATE items SET colour = ? WHERE rel_path = ?", (signature, rel_path)
        )
        self.conn.commit()

    def colour_of(self, rel_path: str) -> bytes | None:
        """البصمة اللونية لصورة، أو None إن لم تُحسب بعد."""
        row = self.conn.execute(
            "SELECT colour FROM items WHERE rel_path = ?", (rel_path,)
        ).fetchone()
        return None if row is None else row["colour"]

    def similar_by_colour(
        self,
        rel_path: str,
        *,
        threshold: float = COLOUR_THRESHOLD_DEFAULT,
        limit: int = 24,
    ) -> list[tuple[str, float]]:
        """الصور التي تشبه هذه لونياً، الأقرب أولاً.

        لا تفتح صورة: تقرأ البصمات المخزّنة فقط، فالسؤال عن صورة في مكتبة
        فيها مئة ألف صورة لا يعني قراءة مئة ألف ملف. صورة بلا بصمة لا تظهر
        في النتائج ولا تُسقط السؤال - تُحسب في الخلف وتظهر في المرة القادمة.
        """
        base = self.colour_of(rel_path)
        if base is None:
            return []
        return self.colour_neighbours(
            base, threshold=threshold, limit=limit, exclude=rel_path
        )

    def colour_neighbours(
        self,
        signature: bytes | None,
        *,
        threshold: float = COLOUR_THRESHOLD_DEFAULT,
        limit: int = 24,
        exclude: str | None = None,
    ) -> list[tuple[str, float]]:
        """الصور الأقرب لوناً لبصمة، الأقرب أولاً.

        الدالة الواحدة التي يقرأها قسم «أقرب الصور لوناً» في التفاصيل والبحث
        بالالتقاط معاً: مقياس واحد، فلا تفترق القائمتان بلا أن يظهر ذلك.
        """
        if signature is None:
            return []
        if exclude is None:
            rows = self.conn.execute(
                "SELECT rel_path, colour FROM items WHERE colour IS NOT NULL"
            )
        else:
            rows = self.conn.execute(
                "SELECT rel_path, colour FROM items"
                " WHERE colour IS NOT NULL AND rel_path != ?",
                (exclude,),
            )
        scored: list[tuple[str, float]] = []
        for row in rows:
            distance = colour_distance(signature, row["colour"])
            if distance <= threshold:
                scored.append((row["rel_path"], distance))
        scored.sort(key=lambda pair: pair[1])
        return scored[:limit]

    def fill_missing_colours(
        self,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        limit: int | None = None,
    ) -> int:
        """يحسب البصمة اللونية لكل صورة لا بصمة لها، ويعيد كم صورة أُكملت.

        يُنادى في الخلف: أول تشغيل على مكتبة قائمة يقرأ كل صورة فيها مرة
        واحدة، وبعدها لا يُقرأ شيء. صورة تعذّرت قراءتها تبقى بلا بصمة
        وتُحاول في المرة القادمة، ولا تُحسب خطأً بصورة لا تشبه شيئاً.
        والقراءة من المصغرة إن وُجدت (``colour_source_path``)، فالصور التي
        جهّزت مصغرتها لا تُفكّ من الأصل.
        """
        self._refuse_when_read_only()
        query = "SELECT rel_path FROM items WHERE colour IS NULL ORDER BY date DESC"
        if limit:
            query += f" LIMIT {int(limit)}"
        rows = list(self.conn.execute(query))
        total = len(rows)
        filled = 0
        self.colour_backfill = (0, total) if total else None
        since_commit = 0
        last_commit = time.monotonic()
        grid = self.colour_grid()

        def fill_one(rel_path: str) -> None:
            """بصمة صورة واحدة: تُحسب وتُكتب، وفشلها لا يُسقط بقية المكتبة."""
            nonlocal filled, since_commit, last_commit
            source = self.colour_source_path(rel_path)
            if not source.exists():
                return
            signature, error = colour_signature_with_reason(source, grid)
            if signature is None:
                # المصغرة قد تكون نصف مكتوبة بينما يكتبها العامل، والأصل هو
                # الملف المستقر: تُقرأ البصمة منه بدل ترك الصورة بلا بصمة.
                # تعذّر الاثنين يعني صورة لا تُقرأ، فتُسجَّل بسببها بدل
                # إسقاطها بصمت.
                original = self.data_dir / rel_path
                if original != source and original.exists():
                    signature, original_error = colour_signature_with_reason(
                        original, grid
                    )
                    error = f"{source.name}: {error} · الأصل: {original_error}"
                if signature is None:
                    self.record_colour_failure(rel_path, error)
                    return
            self.clear_colour_failure(rel_path)
            # لا تُكتب بصمة فوق بصمة: الصفّ اختير لأن بصمته غائبة، وقد تكون
            # كُتبت في أثناء الحساب (قصٌّ أو تدوير أعاد بناء المصغرة وكتب
            # بصمتها). الكتابة هنا كانت تضع بصمة مصغرة قديمة مكان الجديدة،
            # فتخرج الصورة من مجموعتها الصحيحة - قيس 86.3 بحدّ 10.0 - ولا
            # يعيدها شيء لأن الصفّ يقول إن له بصمة.
            cursor = self.conn.execute(
                "UPDATE items SET colour = ?"
                " WHERE rel_path = ? AND colour IS NULL",
                (signature, rel_path),
            )
            if cursor.rowcount:
                filled += 1
            since_commit += 1
            if (
                since_commit >= COLOUR_COMMIT_ROWS
                or time.monotonic() - last_commit >= COLOUR_COMMIT_SECONDS
            ):
                self.conn.commit()
                since_commit = 0
                last_commit = time.monotonic()
                time.sleep(COLOUR_COMMIT_YIELD)

        paths = [row["rel_path"] for row in rows]
        try:
            # العقد في ``run_batch``: صورة واحدة تفشل تُسمّى ويُقال سببها
            # ويكمل الحساب. الحلقة كانت بلا حارس إطلاقاً، فخطأ واحد في صورة
            # واحدة (قفل فهرس، ملف يُسحب في أثنائه) يُسقط حساب بصمات المكتبة
            # كلها - وهو ما لم يره مسح سابق لأن طريقته كانت تصنّف الحلقات
            # التي فيها try وحدها.
            run = run_batch(
                paths,
                fill_one,
                should_stop=should_stop,
                progress=(
                    None
                    if progress is None
                    else (lambda index, rel_path: progress(index, total, Path(rel_path).name))
                ),
            )
            for failure in run.failures:
                # قفل عابر ليس عطلاً في الصورة: الصفّ يبقى بلا بصمة ويُعاد في
                # المرور التالي، ولا يُسجَّل فشلاً دائماً يعطّل إعادة المحاولة.
                if is_transient_index_error(failure_record(failure.error)):
                    continue
                self.record_colour_failure(
                    str(failure.item), failure_record(failure.error)
                )
            self.conn.commit()
        finally:
            self.colour_backfill = None
        return filled

    def _freeze_changes(self, conn: sqlite3.Connection) -> None:
        """يجمّد نصيب اتصال قبل إغلاقه: النسخة رتيبة، لا تنقص أبداً."""
        with contextlib.suppress(sqlite3.Error):
            self._closed_changes += conn.total_changes

    def close(self) -> None:
        """يغلق كل اتصالات الفهرس (الاختبارات، وعند إغلاق التطبيق)."""
        with self._conns_lock:
            conns, self._conns = list(self._conns), []
            for conn in conns:
                self._freeze_changes(conn)
        for conn in conns:
            # إغلاق عند الخروج: اتصال أُغلق سابقاً ليس فشلاً، والمهم أن تُغلق
            # البقية.
            with contextlib.suppress(sqlite3.Error):
                conn.close()
        self._conn = None
        self._local = threading.local()

    def close_thread_connection(self) -> None:
        """يغلق اتصال الخيط الحالي وحده: خيط الخلفية يغلقه حين ينتهي."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        with self._conns_lock:
            if conn in self._conns:
                self._conns.remove(conn)
                self._freeze_changes(conn)
        # اتصال هذا الخيط قد يكون أُغلق مع مكتبة أُغلقت: لا شيء يُفعل به،
        # والخيط يخرج على أي حال.
        with contextlib.suppress(sqlite3.Error):
            conn.close()
        self._local = threading.local()

    @property
    def conn(self) -> sqlite3.Connection:
        """اتصال هذا الخيط: يُنشأ عند أول استخدام، ولا يُشارك بين الخيوط."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self._conn is None:
                self._open()
                conn = self._local.conn
            else:
                conn = self._connect()
                self._local.conn = conn
        return conn

    def colour_grid(self) -> int:
        """مقاس شبكة البصمة المحفوظ، أو الافتراضي إن لم يُحفظ شيء بعد."""
        raw = self._meta(COLOUR_GRID_META)
        try:
            grid = int(raw) if raw is not None else COLOUR_GRID
        except ValueError:
            return COLOUR_GRID
        return grid if grid in COLOUR_GRIDS else COLOUR_GRID

    def signature_count(self) -> int:
        """عدد البصمات المحسوبة الآن لصور المكتبة: الرقم الذي يُقال قبل مسحها.

        والشرط ``status = 'ok'`` جزء من العدّ لا زيادة: صورة ذهب ملفها ليست
        صورة ستُعاد بصمتها، والرقم هنا يُقال في حوار «ستُمسح بصمة اللون لـN
        صور، وتُعاد في الخلف: تقدير كذا». بلا الشرط قال الحوار ذلك عن صورة
        ليست في المكتبة، وقدّر زمناً لعمل لن يقع (قيس 00:16: 3 بصمات مقابل
        صورتين). وهو الصنف نفسه الذي أُغلق في القرار 79 من جهة العرض.
        """
        row = self.conn.execute(
            "SELECT count(*) AS n FROM items WHERE status = 'ok' AND colour IS NOT NULL"
        ).fetchone()
        return int(row["n"])

    def colour_threshold(self) -> float:
        """الحد الافتراضي المحفوظ، أو الافتراضي المصدري إن لم يُحفظ شيء."""
        raw = self._meta(COLOUR_THRESHOLD_META)
        try:
            value = float(raw) if raw is not None else COLOUR_THRESHOLD_DEFAULT
        except ValueError:
            return COLOUR_THRESHOLD_DEFAULT
        return min(max(value, COLOUR_THRESHOLD_MIN), COLOUR_THRESHOLD_MAX)

    def set_colour_threshold(self, value: float) -> None:
        """يحفظ الحد الافتراضي، ولا يمسّ البصمات: البصمة لا تعرف الحد."""
        if not COLOUR_THRESHOLD_MIN <= value <= COLOUR_THRESHOLD_MAX:
            raise UserFacingValueError(f"حد خارج المدى: {value}")
        with self.conn:
            self._set_meta(COLOUR_THRESHOLD_META, f"{value:g}")

    def set_colour_grid(self, grid: int) -> int:
        """يغيّر شبكة البصمة ويُبطل كل بصمة قائمة مرة واحدة.

        بصمة شبكة أخرى لا تُقارن بهذه، فإبقاؤها يعني قراءة تشابه من أرقام
        لا تعني شيئاً. يعيد عدد البصمات التي أُبطلت، وهو الرقم الذي يُقال
        للمستخدم قبل أن ينتظر إعادة الحساب.
        """
        self._refuse_when_read_only()
        if grid not in COLOUR_GRIDS:
            raise UserFacingValueError(f"شبكة غير مدعومة: {grid}")
        if grid == self.colour_grid():
            return 0
        with self.conn:
            row = self.conn.execute(
                "SELECT count(*) AS n FROM items WHERE colour IS NOT NULL"
            ).fetchone()
            cleared = int(row["n"])
            self.conn.execute("UPDATE items SET colour = NULL")
            # سبب الفشل سُجّل على الشبكة القديمة، فلا يبقى بعد تبديلها
            self.conn.execute("DELETE FROM colour_failures")
            self._set_meta(COLOUR_GRID_META, str(grid))
        return cleared

    LAST_SCAN_META = "last_scan_at"

    def last_scan_at(self) -> datetime | None:
        """وقت آخر فحص كامل للقرص، أو None إن لم يُفحص بعد.

        عدّ «الكل» يُقرأ من الفهرس، والفهرس يتبع آخر فحص: صورة حُذفت من خارج
        البرنامج تبقى معدودة حتى يُفحص. فالسؤال «على أي شيء يستند هذا الرقم»
        جوابه هذا الوقت، ولا يُخزَّن في الذاكرة لأنه يُقرأ بعد إعادة التشغيل.
        """
        value = self._meta(self.LAST_SCAN_META)
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            # قيمة قديمة أو مكتوبة بيد: «لا يُعرف» أصدق من وقت مخترع.
            return None

    def _meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def row(self, rel_path: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM items WHERE rel_path = ?", (rel_path,)
        ).fetchone()

    def fill(self, target: dict) -> None:
        """يحمّل كل السجلات في الخريطة (للاختبارات والكود الذي ي iterating)."""
        for row in self.conn.execute("SELECT * FROM items ORDER BY rel_path"):
            if not dict.__contains__(target, row["rel_path"]):
                dict.__setitem__(target, row["rel_path"], self.entry_from_row(row))

    def _migrate_legacy(self) -> None:
        """يستورد library.json مرة واحدة عند إنشاء الفهرس، ثم يزيله من الطريق.

        تحذير لمن يكتب الترحيل التالي: التراجع النظيف الذي يمحو ما وصل من
        بيانات المستخدم ليس سلامة، بل خسارة باسم حسن. ملف قديم فيه ألف صفّ
        يُستورد منها 999 ثم يفشل واحد: إسقاط المعاملة كلها يعيد الفهرس فارغاً
        ويقول «لم يتغيّر شيء» - وهو صادق عن قاعدة البيانات، كاذب عن العمل الذي
        وقع. ولهذا صار كل صفّ يُستورد على حِدته، والصفّ الذي يفشل يُقال باسمه.

        والسؤال الثاني ليس «هل هناك معاملة؟» بل «ماذا تغطّي؟»: المعاملة تغطّي
        ما في قاعدة البيانات وحدها. نسخة ``library.json`` الاحتياطية ونقلُه
        جانباً يقعان خارجها، فيمكن أن ينجح الالتزام ويفشل ما بعده. ما يخرج من
        قاعدة البيانات يُقال عن فشله في الإشعار، لا يُفترض نجاحه.
        """
        legacy = self.legacy_file
        if not legacy.exists():
            return

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        backup = self.backups_dir / safe_file_name(f"library-{stamp}.json")
        backup_note = f"ونُسخت نسخة احتياطية في {backup.name}"
        try:
            shutil.copy2(legacy, backup)
        except OSError as error:
            # الرسالة كانت تقول «نُسخت نسخة احتياطية» ولو فشل النسخ نفسه:
            # قول ما جرى أهم من طمأنة كاذبة.
            backup_note = f"ولم تُنسخ نسخة احتياطية: {describe_io_error(error)}"

        try:
            raw = json.loads(legacy.read_text(encoding="utf-8"))
            items = raw.get("items") or {}
            groups = raw.get("duplicates") or []
            if not isinstance(items, dict):
                raise UserFacingValueError("items ليس قاموساً")
        except (OSError, json.JSONDecodeError, ValueError, AttributeError):
            target = legacy.with_name(safe_file_name(f"library.json.corrupt-{stamp}"))
            try:
                legacy.replace(target)
                self.notices.append(
                    "ملف library.json غير صالح؛ نُقل إلى "
                    f"{target.name} ولم يُحذف شيء من الصور."
                )
            except OSError:
                self.notices.append("ملف library.json غير صالح وتعذر نقله.")
            self._set_meta("legacy_corrupt", stamp)
            self.conn.commit()
            return

        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        report = ImportReport(planned=len(items))

        def import_one(pair: tuple[str, object]) -> None:
            """صفّ واحد من library.json: يُستورد، وفشله لا يُسقط الباقي."""
            rel_path, item = pair
            if not isinstance(item, dict):
                return
            try:
                date = datetime.fromisoformat(str(item["date"]))
            except (KeyError, ValueError):
                date = None
            name = str(item.get("name") or Path(str(rel_path)).stem)
            thumb = item.get("thumb")
            crop = item.get("crop")
            self.conn.execute(
                "INSERT OR REPLACE INTO items("
                "rel_path, folder, name, date, thumb, crop, content_hash, size,"
                " mtime, status, added_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, NULL, 0, 0, 'ok', ?, ?)",
                (
                    str(rel_path),
                    folder_of(str(rel_path)),
                    name,
                    (date or datetime.fromtimestamp(0)).isoformat(sep=" "),
                    str(thumb) if thumb else None,
                    json.dumps(crop) if crop else None,
                    now,
                    now,
                ),
            )

        # العقد في ``run_batch``: صفّ واحد غريب في ملف قديم لا يجوز أن يُسقط
        # بيانات المكتبة كلها. وقبلها كانت الحلقة بلا حارس داخل معاملة واحدة:
        # التراجع شامل، فالنتيجة «نظيفة» - ولا شيء من بيانات المستخدم القديمة
        # يُستورد، ولا كلمة تقول لماذا.
        with self.conn:
            run = run_batch(list(items.items()), import_one)
            imported = run.done
            report.failed = len(run.failures)
            if run.failures:
                report.failure = run.failures[0].reason
                report.failure_name = Path(str(run.failures[0].item[0])).name

            groups_done = 0
            groups_failed = 0
            for index, group in enumerate(groups, start=1):
                members = [str(path) for path in group]
                if len(members) < 2:
                    continue
                try:
                    self.conn.execute(
                        "INSERT OR IGNORE INTO duplicate_groups(id) VALUES(?)", (index,)
                    )
                    self.conn.executemany(
                        "INSERT OR IGNORE INTO duplicate_members(group_id, rel_path) "
                        "VALUES(?, ?)",
                        [(index, member) for member in members],
                    )
                except sqlite3.Error:
                    groups_failed += 1
                    continue
                groups_done += 1

            self._set_meta("legacy_imported", stamp)
            self._set_meta("legacy_items", str(imported))

        # نقل library.json بعد ترحيله. وهذا ما لا تغطّيه المعاملة: كتابة
        # الفهرس نجحت، والملف قد يبقى (مقفول في نافذة أخرى). الكلمة تقول
        # الحاصل: من قرأ «نُقل» ثم وجد الملف في مكانه لم يقرأ كذباً.
        moved_aside = True
        try:
            legacy.replace(legacy.with_name("library.json.migrated"))
        except OSError:
            moved_aside = False
        said = f"تم نقل بيانات {photo_count(imported)} من library.json إلى الفهرس، {backup_note}."
        if report.failed:
            said = (
                f"استُوردت بيانات {photo_count(imported)} من library.json، وتعذّرت"
                f" {photo_count(report.failed, accusative=True)}، أوّلها «{report.failure_name}»:"
                f" {report.failure}. {backup_note}."
            )
        if groups_failed:
            said += " وتعذّرت " + arabic_count(
                groups_failed,
                one="مجموعة تكرار واحدة",
                two="مجموعتا تكرار",
                few="مجموعات تكرار",
                many="مجموعة تكرار",
            ) + "."
        if not moved_aside:
            said += (
                " وبقي ملف library.json في مكانه (مقفول)، ولا يُقرأ مرة أخرى"
                " إلا إذا أُعيد بناء الفهرس."
            )
        self.notices.append(said)

    # -- التحميل ----------------------------------------------------------

    def entry_from_row(self, row: sqlite3.Row) -> Entry:
        thumb = row["thumb"]
        crop = row["crop"]
        try:
            date = datetime.fromisoformat(row["date"])
        except ValueError:
            date = datetime.fromtimestamp(0)
        # مفتاح صفّ في السلة هو مساره في السلة، وملفه هناك: ``path`` يقول
        # أين الملف فعلاً لا أين كان.
        trashed_file = row["trash_path"] if row["status"] == "trashed" else None
        return Entry(
            rel_path=row["rel_path"],
            name=row["name"],
            date=date,
            path=(self.root / trashed_file)
            if trashed_file
            else self.data_dir / Path(row["rel_path"]),
            thumb_path=(self.root / thumb) if thumb else None,
            card_thumb=(self.root / row["card"]) if row["card"] else None,
            fit_view=(self.root / row["fit"]) if row["fit"] else None,
            crop=json.loads(crop) if crop else None,
            rotate=int(row["rotate"] or 0),
            angle=float(row["angle"] or 0),
            content_hash=row["content_hash"],
            size=row["size"],
            mtime=row["mtime"],
            status=row["status"],
            time_known=bool(row["time_known"]),
            date_source=row["date_source"],
        )

    def _load_groups(self) -> list[list[str]]:
        groups: dict[int, list[str]] = {}
        for row in self.conn.execute(
            "SELECT group_id, rel_path FROM duplicate_members ORDER BY group_id, rel_path"
        ):
            groups.setdefault(row["group_id"], []).append(row["rel_path"])
        return [members for members in groups.values() if len(members) > 1]

    def _member_stamps(self) -> dict[str, tuple[int | None, float | None]]:
        """حالة كل عضو كما خُتمت لحظة الإعلان أو التحقق."""
        return {
            row["rel_path"]: (row["size"], row["mtime"])
            for row in self.conn.execute(
                "SELECT rel_path, size, mtime FROM duplicate_members"
            )
        }

    def stamp_legacy_groups(self) -> int:
        """يختم أعضاء المجموعات المورّثة بحالتهم الحالية، مرة واحدة، ويقول كم.

        مجموعة أُعلنت قبل أن تُحفظ الحالات لا يُعرف عنها شيء: لا يُقال إنها
        متطابقة (لم تُقس) ولا إنها تغيّرت (قد تكون كما هي). فتُختم بحالتها
        الحالية عند أول إقلاع، ومن ثمّ يُقاس تغيّرها بالحالة المخزومة. وهذا
        إقرار لا قياس: التغيير الذي وقع قبل الترقية لا يُمسك، ويُمسك ما بعده.
        """
        rows = self.conn.execute(
            "SELECT rel_path FROM duplicate_members WHERE size IS NULL OR mtime IS NULL"
        ).fetchall()
        stamped = self.stamp_paths([row["rel_path"] for row in rows])
        return stamped

    def duplicate_groups_state(self) -> DuplicateState:
        """ثلاث حالات لكل مجموعة، مقيسة بالرخيص: وجود الملف وحجمه وطابعه.

        «مجموعة مكررة» ادّعاء عن الملفات لا عن الإعلان. والمجموعة تُعلَن بفعل
        صاحب المكتبة، ثم تُقاس بعدها بحالة كل عضو: ملفه موجود؟ وحالته هي التي
        خُتمت لحظة الإعلان؟ ولا تُقرأ بايتات هنا، لأن هذا عدّ يمرّ على الشريط؛
        البصمة الكاملة تبقى في ``dedupe_group`` لحظة النقل. والثمن المعلوم:
        ملف تغيّر محتواه وبقي حجمه وطابعه يمرّ هنا، ويُمسك هناك.
        """
        state = DuplicateState()
        stamps = self._member_stamps()
        for group in self.duplicate_groups:
            verdict = "intact"
            for rel_path in group:
                entry = self.entries.get(rel_path)
                current = file_stamp(entry.path) if entry is not None else None
                if entry is None or current is None:
                    verdict = "broken"
                    break
                recorded = stamps.get(rel_path)
                if (
                    recorded
                    and recorded[0] is not None
                    and recorded[1] is not None
                    and (
                        int(recorded[0]) != current[0]
                        or abs(float(recorded[1]) - current[1] / 1_000_000_000) > 0.001
                    )
                ):
                    verdict = "changed"
                    break
            if verdict == "intact":
                state.intact.append(group)
            elif verdict == "changed":
                state.changed.append(group)
            else:
                state.broken.append(group)
        return state

    def _save_groups(self) -> None:
        """يعيد كتابة مجموعات التكرار في الفهرس من الذاكرة (عددها صغير).

        ولا يرفع: من يناديها بعد عملية وقعت فعلاً (نُقل ملف إلى السلة، أو
        حُذف صفّ). ورفعُ استثناء هنا يقول للمستخدم «تعذّر» عن عمل نجح، فيعيده
        أو يظنّ الصورة في مكانها. والجدول مشتقّ من ``duplicate_groups`` في
        الذاكرة، فيُعاد بناؤه في التغيير التالي؛ وما يضيع بينهما هو عرض
        المجموعات، لا صورة. ويُقال مرة واحدة في الإشعارات، لا في كل تغيير.
        """
        try:
            with self.conn:
                # الحالات تُقرأ قبل الحذف وتُعاد كما هي: الجدول يُعاد بناؤه من
                # الذاكرة، والذاكرة تعرف المسارات لا حالات الملفات. وبلا هذا
                # تُمحى الحالات عند أول ربط أو فصل، فتصير كل مجموعة «لم تُقس».
                stamps = {
                    row["rel_path"]: (row["size"], row["mtime"])
                    for row in self.conn.execute(
                        "SELECT rel_path, size, mtime FROM duplicate_members"
                    )
                }
                self.conn.execute("DELETE FROM duplicate_members")
                self.conn.execute("DELETE FROM duplicate_groups")
                for index, group in enumerate(self.duplicate_groups, start=1):
                    self.conn.execute(
                        "INSERT INTO duplicate_groups(id) VALUES(?)", (index,)
                    )
                    self.conn.executemany(
                        "INSERT OR IGNORE INTO duplicate_members"
                        "(group_id, rel_path, size, mtime) VALUES(?, ?, ?, ?)",
                        [
                            (index, member, *stamps.get(member, (None, None)))
                            for member in group
                        ],
                    )
        except sqlite3.Error as error:
            if not self._groups_notice_said:
                self._groups_notice_said = True
                self.notices.append(
                    f"تعذّر حفظ فهرس التكرار: {describe_io_error(error)}."
                    " صورك في مكانها، وفهرس التكرار يُعاد بناؤه عند التغيير التالي."
                )
            return
        self._groups_notice_said = False

    def save(self) -> None:
        """يحفظ أي تغيير معلّق. الكتابة تحدث فوراً مع كل عملية، فالنداء للتوافق."""
        self.conn.commit()

    # -- الكتابة على سجل واحد --------------------------------------------

    def _insert_entry(
        self,
        rel_path: str,
        name: str,
        date: datetime,
        *,
        thumb: str | None = None,
        crop: list[int] | None = None,
        content_hash: str | None = None,
        size: int = 0,
        mtime: float = 0.0,
        status: str = "ok",
        time_known: bool = True,
        colour: bytes | None = None,
        # بلا افتراضي عمداً: من يُدخل صفاً يعرف من أين جاء تاريخه. الاسم
        # الافتراضي كان يُنسب إلى الاسم تاريخاً لم يُقرأ منه (32cc6e5).
        date_source: str | None,
    ) -> None:
        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        # الصف القائم يُحدَّث ولا يُمحى: INSERT OR REPLACE يحذف الصف ويكتب آخر
        # مكانه، فتضيع معه زاوية الصورة ودورانها وقصّها وتاريخ إضافتها. والصف
        # القائم يحدث فعلاً: خيطان يضيفان الملف نفسه، أو صورة مخفية تعود، أو
        # إعادة إدخال في سباق بين الإضافة والفحص. ما يُعاد كتابته هو ما يصف
        # الملف الآن؛ وما يخصّ الصورة يبقى.
        self.conn.execute(
            "INSERT INTO items("
            "rel_path, folder, name, date, thumb, crop, content_hash, size, mtime,"
            " status, time_known, added_at, updated_at, colour, date_source) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(rel_path) DO UPDATE SET "
            "folder = excluded.folder, name = excluded.name, date = excluded.date,"
            " thumb = excluded.thumb, content_hash = excluded.content_hash,"
            " size = excluded.size, mtime = excluded.mtime,"
            " status = excluded.status, time_known = excluded.time_known,"
            " updated_at = excluded.updated_at,"
            " colour = COALESCE(excluded.colour, colour),"
            " date_source = COALESCE(excluded.date_source, date_source)",
            (
                rel_path,
                folder_of(rel_path),
                name,
                date.isoformat(sep=" "),
                thumb,
                json.dumps(crop) if crop else None,
                content_hash,
                size,
                mtime,
                status,
                1 if time_known else 0,
                now,
                now,
                colour,
                date_source,
            ),
        )

    def _touch(self, rel_path: str, **fields) -> None:
        """يحدّث حقولاً محددة في سجل واحد."""
        if not fields:
            return
        fields["updated_at"] = datetime.now().isoformat(sep=" ", timespec="seconds")
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self.conn.execute(
            f"UPDATE items SET {assignments} WHERE rel_path = ?",
            (*fields.values(), rel_path),
        )

    def _thumb_rel(self, path: Path | None) -> str | None:
        if path is None:
            return None
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            # مسار خارج مجلد المكتبة: ليس له مسار نسبي، فيُعاد None عمداً.
            return None

    def _stored(self, entry: Entry) -> Entry:
        """السجل الحيّ في الذاكرة لنفس المسار (بعد الفحص تُعاد الكائنات)."""
        return self.entries.get(entry.rel_path, entry)

    # -- الفحص ------------------------------------------------------------

    def _walk(
        self,
        lost: list[str] | None = None,
        unreadable: list[str] | None = None,
        unreadable_entries: list[str] | None = None,
    ) -> dict[str, Path]:
        """كل ملفات الصور داخل Data، وكل مجلداتها (بما فيها الفارغة).

        يستخدم ``os.scandir`` بدل ``rglob`` لأن DirEntry يحمل نوع العنصر
        جاهزاً، فيوفّر نداءي نظام لكل ملف على القرص.

        مجلد يختفي بين سرده وقراءته، كأن يحذفه المستخدم أو ينقله من Explorer
        أثناء الفحص، يُتخطّى فرعه وحده ويُضاف إلى ``lost``. إسقاط الفحص كله من
        أجله يجعل مكتبة كاملة تبدو مفقودة لأن مجلداً واحداً تحرّك.
        """
        found: dict[str, Path] = {}
        dirs: list[str] = []
        stack: list[tuple[Path, str]] = [(self.data_dir, "")]
        while stack:
            directory, prefix = stack.pop()
            try:
                with os.scandir(directory) as entries:
                    for item in entries:
                        try:
                            if item.is_dir(follow_symlinks=False):
                                relative = f"{prefix}{item.name}"
                                # لا يمكن دمج الشرطين: stack.append يعمل في الحالتين
                                if not any(
                                    part.startswith(".") for part in Path(relative).parts
                                ):
                                    dirs.append(relative)
                                stack.append((Path(item.path), f"{relative}/"))
                            elif (
                                item.is_file(follow_symlinks=False)
                                and Path(item.name).suffix.lower() in IMAGE_EXTENSIONS
                                # حارس لا قاعدة: نسخة صدّرها المستخدم إلى Data بيده
                                and not EDITED_NAME.search(Path(item.name).stem)
                            ):
                                found[f"{prefix}{item.name}"] = Path(item.path)
                        except OSError as error:
                            # عنصر تعذّر فحصه (is_file/is_dir): يُتخطّى وحده،
                            # وإسقاط المشي كله من أجله يجعل مكتبة تبدو مفقودة.
                            # والقاعدة: لا يُعلَن شيء مفقوداً إلا إذا نُظر إليه
                            # ولم يوجد. عنصر اختفى فعلاً (ENOENT) يُتخطّى
                            # ويُعلَّم مفقوداً كالمعتاد، وعنصر قائم تعذّر فحصه
                            # يُسمّى ويبقى على حاله.
                            if not isinstance(
                                error, (FileNotFoundError, NotADirectoryError)
                            ) and unreadable_entries is not None:
                                unreadable_entries.append(f"{prefix}{item.name}")
                            continue
            except OSError as error:
                # مجلد تعذّر سرده: يُتخطّى فرعه، فلا تُعلن مكتبة كاملة مفقودة
                # من أجل مجلد واحد. والسببان ليسا واحداً: مجلد اختفى فعلاً
                # (ENOENT) يُسمّى في ``lost``، ومجلد قائم لا يُقرأ (صلاحية أو
                # عطل قرص) يُسمّى في ``unreadable`` - لأن قول «اختفى» عن مجلد
                # يراه المستخدم في الشجرة كذب، ويجعله يظنّ صوره ضاعت.
                name = prefix.rstrip("/") or directory.name
                if isinstance(error, (FileNotFoundError, NotADirectoryError)):
                    if lost is not None:
                        lost.append(name)
                elif unreadable is not None:
                    unreadable.append(name)
                continue
        self._dirs = sorted(dirs)
        return found

    def integrity_report(self) -> IntegrityReport:
        """يقارن الفهرس بالقرص في الاتجاهين: صفوف بلا ملف، وملفات بلا صفّ.

        يمشي على القرص بالدالة نفسها التي يمشي بها الفحص، فتعريف «ملف تتتبّعه
        المكتبة» واحد: صورة بامتداد معروف، وليست نسخة صدّرها المستخدم بيده.
        والقراءة في لقطة واحدة، فلا يقول التقرير شيئاً عن حالة لم توجد.
        """
        report = IntegrityReport()
        with self._read_snapshot() as conn:
            rows = conn.execute(
                "SELECT rel_path, status, trash_path, thumb, card,"
                " thumb_stamp, rotate, angle, crop, content_hash FROM items"
                " ORDER BY rel_path"
            ).fetchall()
        skipped_entries: list[str] = []
        on_disk = self._walk(report.lost_folders, report.unreadable, skipped_entries)
        # الموضع الذي لم يُفحص واحد في نظر التقرير، سواء كان مجلداً أو عنصراً:
        # كلاهما يعني «لم أنظر هنا»، وكلاهما يجعل الأعداد أقلّ من الحقيقة.
        report.unreadable.extend(skipped_entries)
        skipped_areas = list(report.unreadable) + list(report.lost_folders)
        known: set[str] = set()
        for row in rows:
            rel_path = row["rel_path"]
            known.add(rel_path)
            status = row["status"]
            if status == "trashed":
                trash_path = row["trash_path"]
                if not trash_path or not (self.root / trash_path).exists():
                    # الاسم الذي يعرفه المستخدم هو مسار الصورة الأصلي، لا
                    # مسارها داخل السلة.
                    report.missing_in_trash.append(self.data_rel_path(rel_path))
            elif status == "missing":
                if rel_path in on_disk:
                    # عاد الملف: لا يُقال إنه غائب، ويُقال إن الفهرس يجهل عودته.
                    report.returned.append(rel_path)
                else:
                    report.known_missing.append(rel_path)
            elif status == "ok":
                report.rows += 1
                if rel_path not in on_disk:
                    # داخل منطقة لم تُقرأ: لا يُقال «بلا ملف» ولا «سليم».
                    if any(
                        rel_path == area or rel_path.startswith(f"{area}/")
                        for area in skipped_areas
                    ):
                        report.unchecked.append(rel_path)
                    else:
                        report.missing.append(rel_path)
                    continue
                # المشتقات تُقاس بعد التأكد من الأصل: مصغرة صورة غائبة ليست
                # مشكلة مصغرة.
                thumb = row["thumb"]
                thumb_file = (
                    (self.root / thumb) if thumb else self.thumbnail_path_for(rel_path)
                )
                # البقية تُقاس قبل المصغرة: صفّ انقطعت إعادة بنائه يفقد مصغرته
                # ويترك ملفاً لا يعرف به غيره، فيُقال الاثنان لا أحدهما.
                if thumb_file.with_name(thumb_file.name + ".rebuild").exists():
                    report.orphan_backups.append(rel_path)
                if thumb is None or not thumb_file.exists():
                    report.no_thumbnail.append(rel_path)
                    continue
                card = row["card"]
                if not card or not (self.root / card).exists():
                    report.no_card.append(rel_path)
                stamp = row["thumb_stamp"]
                if not stamp:
                    report.unmeasured.append(rel_path)
                elif stamp != self._thumb_stamp(row):
                    report.stale_settings.append(rel_path)
                try:
                    if thumb_file.stat().st_mtime < on_disk[rel_path].stat().st_mtime:
                        report.stale_derived.append(rel_path)
                except OSError:
                    # الأصل اختفى بين المشي والقياس: يُعدّ في missing عند
                    # الفحص التالي، ولا يُدّعى عنه شيء هنا.
                    pass
        report.untracked = sorted(set(on_disk) - known)
        return report

    def rebuild_thumbnail(self, entry: Entry) -> bool:
        """يعيد بناء المصغرة من إعداداتها الحالية، فتسجّل بصمتها من جديد.

        يُطلب من صاحب المكتبة لا من تلقاء نفسه: هو الطريق الذي يجعل صفاً «لم
        يُقس» مقيساً بلا أن يصير الفحص كاتباً. ولا يكتب البصمة هنا - الباني
        يكتبها، وهذا نداء متعمّد له.

        والقديمة تُنحّى ولا تُحذف: إجراء يُصلح لا يجوز أن يترك المكتبة أسوأ
        مما وجدها، فمصغرة فشل بناؤها تعود إلى مكانها كما كانت.
        """
        self._refuse_when_read_only()
        thumb = entry.thumb_path or self.thumbnail_path_for(entry.rel_path)
        backup = thumb.with_name(thumb.name + ".rebuild")
        if not thumb.exists() and backup.exists():
            # بقية إعادة بناء انقطعت: المصغرة القديمة هي هذا الملف، ولا شيء
            # غيرها. تُستعاد أولاً فتصير هي القديمة التي تُنحّى وتُعاد عند
            # الفشل، بدل أن يُبنى بجانبها ملف يتيم إلى الأبد.
            with contextlib.suppress(OSError):
                backup.replace(thumb)
        moved = False
        if thumb.exists():
            # النقل قد يفشل (مقفول أو قرص ممتلئ): عندها يُبنى فوق الملف
            # القائم، وهو ما كان يحدث قبل هذا الإجراء.
            with contextlib.suppress(OSError):
                thumb.replace(backup)
                moved = True
        entry.thumb_path = None
        try:
            built = self.ensure_thumbnail(entry) is not None
        except Exception:
            # فشل البناء يُبلَّغ عنه بنتيجة False ورسالة المستدعي، وليس هنا؛
            # والمهم أن القديمة تعود، فلا يخسر شيء.
            built = False
        if not built:
            if moved and backup.exists():
                # استعادة القديمة بعد فشل البناء: لو تعذّرت (مقفولة) فبقية
                # المصغرة باقية في مكانها ويعدّها الفحص، ولا شيء آخر يُفعل.
                with contextlib.suppress(OSError):
                    backup.replace(thumb)
                entry.thumb_path = thumb
            return False
        backup.unlink(missing_ok=True)
        return True

    @staticmethod
    def _thumb_stamp(row: sqlite3.Row) -> str:
        """بصمة ما بُنيت به المصغرة: المحتوى ثم التدوير ثم التسوية ثم القص.

        تُحسب من الصفّ الحالي في كل مرة، لا تُقرأ من عمود مخزَّن: قراءة قيمة
        مخزَّنة كانت ستجعل المقارنة بين الشيء ونفسه.
        """
        crop = row["crop"] or ""
        angle = float(row["angle"] or 0)
        content = row["content_hash"] or ""
        return f"{content}|{int(row['rotate'] or 0) % 4}|{angle:.2f}|{crop}"

    def _record_thumb_stamp(self, entry: Entry, stamp: str | None = None) -> str | None:
        """يسجّل بصمة الإعدادات التي بُنيت بها المصغرة.

        البصمة تُمرَّر من الباني حين يعرفها: هي التي قرأها قبل البناء. قراءتها
        من الصفّ بعد الكتابة كانت تسجّل إعداداتٍ غيّرها المستخدم في أثناء
        البناء، فتُعرض مصغرة قصٍّ قديم كأنها الحالية ولا يعيدها شيء. وحين لا
        تُمرَّر - كما في القص، بعد أن صار الصفّ يصف الملف - تُقرأ من الصفّ.

        هذا هو الكاتب الوحيد لهذا العمود، ويُستدعى من بانِي المصغرة وحده
        (``ensure_thumbnail`` و``make_thumbnail``). أي كاتب آخر - نقل، أو
        إعادة تسمية، أو فحص - يجعل المخزَّن والحالي شيئاً واحداً، فيصير الفحص
        تصفيقاً لنفسه.
        """
        if stamp is None:
            row = self.row(entry.rel_path)
            if row is None:
                return None
            stamp = self._thumb_stamp(row)
        self.conn.execute(
            "UPDATE items SET thumb_stamp = ? WHERE rel_path = ?",
            (stamp, entry.rel_path),
        )
        self.conn.commit()
        return stamp

    def scan(
        self,
        *,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> int:
        """يزامن الفهرس مع مجلد Data ويعيد عدد الصور الجديدة.

        لا يحذف شيئاً: الملفات التي اختفت تُعلَّم ``missing`` فقط، وإذا كان
        مجلد Data غير متاح لا يُلمس الفهرس إطلاقاً. ولا يغيّر تاريخاً محفوظاً.
        """
        self._refuse_when_read_only()
        return self._scan(force=False, should_stop=should_stop, progress=progress).added

    def rescan_from_disk(
        self,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> ScanReport:
        """يقرأ كل صورة من جديد، متجاهلاً الحجم والطابع الزمني المحفوظين.

        الفحص العادي يعرف أن الصورة تغيّرت من حجمها أو طابعها الزمني: قياس
        رخيص يكفي في العادة، ويكذب حين يتغيّر المحتوى ويبقى الحجم والطابع
        كما هما (نسخ فوق الملف داخل نبضة ساعة واحدة، أو أداة تحفظ الطابع).
        هذا الإجراء يسأل المحتوى نفسه، فيقرأ أول 128 كيلوبايت من كل صورة،
        فمئة ألف صورة تعني قراءة جيجابايتات: لذلك يقبل الإيقاف بين صورة وأخرى.
        """
        self._refuse_when_read_only()
        return self._scan(force=True, should_stop=should_stop, progress=progress)

    def _scan(
        self,
        force: bool,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> ScanReport:
        report = ScanReport()
        self.data_available = self.data_dir.is_dir()
        if not self.data_available:
            return report
        lost: list[str] = []
        unreadable: list[str] = []
        unreadable_entries: list[str] = []
        try:
            found = self._walk(lost, unreadable, unreadable_entries)
        except OSError:
            self.data_available = False
            return report

        rows = {
            row["rel_path"]: row
            for row in self.conn.execute(
                "SELECT rel_path, size, mtime, content_hash, status, thumb,"
                " crop, rotate, angle FROM items"
            )
        }

        # سجلات مفقودة يمكن أن تعود بمسار جديد: إعادة تسمية أو نقل من Explorer.
        # البصمة تعرّف الصورة، فتعود بياناتها الوصفية معها بدل أن تُفقد.
        orphans: dict[str, str] = {}
        for rel_path, row in rows.items():
            if rel_path in found:
                continue
            if row["content_hash"]:
                orphans.setdefault(row["content_hash"], rel_path)

        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        report.planned = len(found)
        # ملفات ظهرت في مسار محجوز لصورة في السلة: ليست صورها، ولا تُدمج في
        # سجلها. تُعدّ وتُسمّى، فلا يبقى ملف في مجلد المكتبة بلا كلمة.
        blocked_by_trash: list[str] = []

        def scan_one(rel_path: str, path: Path) -> None:
            # جسم الصورة الواحدة: العقد في ``run_batch``، فصورة واحدة تفشل
            # تُسمّى ويُقال سببها، ويكمل الفحص على الباقي.
            row = rows.get(rel_path)
            # الحجم والطابع ثم البصمة: الملف قد يختفي بين سرده وقراءته،
            # وقراءته هي أول ما يكشف ذلك. تخطّيه وعدّه أصدق من إسقاط
            # الفحص كله، ومن إدخال سجل لصورة لم تعد موجودة.
            stat = path.stat()
            stat_changed = row is not None and (
                row["size"] != stat.st_size
                or abs(row["mtime"] - stat.st_mtime) > 1e-6
            )
            digest = (
                file_hash(path) if row is None or force or stat_changed else None
            )
            report.checked += 1
            if progress is not None:
                progress(report.checked, report.planned, rel_path)
            if row is None:
                # التاريخ يُقرأ من اسم الملف هنا مرة واحدة فقط، ثم يبقى
                # التاريخ المحفوظ هو المرجع (انظر قاعدة التاريخ أعلى الملف).
                parts = parse_timestamp_parts(path.stem)
                if parts is not None:
                    date, time_known = parts
                    date_source = "name"
                else:
                    taken = exif_taken_at(path)
                    if taken is not None:
                        # الصورة تقول متى التُقطت: تاريخ معروف بوقته
                        date, time_known, date_source = taken, True, "exif"
                    else:
                        # آخر ملاذ: تاريخ تعديل الملف، وهو تاريخ النسخ لا
                        # التصوير. تاريخ مُخمَّن لا يُعرض كأنه معروف،
                        # فالوقت لا يُقال (والفحص التالي لا يغيّره).
                        date, time_known = datetime.fromtimestamp(stat.st_mtime), False
                        date_source = "mtime"
                name = default_name(path, date)
                adopted = orphans.pop(digest, None) if digest else None
                if adopted is not None:
                    # نفس المحتوى ظهر بمسار جديد: ننقله بالسجل القديم
                    # فنحتفظ بالاسم والتاريخ والقص ومجموعة التكرار.
                    with self.conn:
                        self.conn.execute(
                            "UPDATE items SET rel_path = ?, folder = ?, size = ?,"
                            " mtime = ?, status = 'ok', updated_at = ?"
                            " WHERE rel_path = ?",
                            (
                                rel_path,
                                folder_of(rel_path),
                                stat.st_size,
                                stat.st_mtime,
                                now,
                                adopted,
                            ),
                        )
                        self.conn.execute(
                            "UPDATE duplicate_members SET rel_path = ?"
                            " WHERE rel_path = ?",
                            (rel_path, adopted),
                        )
                        # وسجلّا الفشل مفتاحهما المسار: يتبعان الصورة، وإلا
                        # بقيا على مسار صار حرّاً وحُرِم ساكنه الجديد من
                        # مصغرته (قيس: نُقل الملف من Explorer، فبقي السجلّ
                        # على المسار القديم).
                        self._carry_failure_records(adopted, rel_path)
                    # والمفتاح القديم لا يبقى في الذاكرة: كان يبقى كائناً
                    # بلا صفّ في الخريطة، فمن يقرأ الخريطة يجد صورة في مسار
                    # لا صفّ له (قيس: بعد النقل كان في الذاكرة مفتاحان).
                    dict.pop(self.entries, adopted, None)
                    row = self.row(rel_path)
                    if row is not None:
                        dict.__setitem__(
                            self.entries, rel_path, self.entry_from_row(row)
                        )
                    return
                self._insert_entry(
                    rel_path,
                    name,
                    date,
                    content_hash=digest,
                    size=stat.st_size,
                    mtime=stat.st_mtime,
                    time_known=time_known,
                    date_source=date_source,
                )
                dict.__setitem__(
                    self.entries,
                    rel_path,
                    Entry(
                        rel_path=rel_path,
                        name=name,
                        date=date,
                        path=path,
                        content_hash=digest,
                        size=stat.st_size,
                        mtime=stat.st_mtime,
                        time_known=time_known,
                        # المصدر يُحمَل مع الكائن كما في الصفّ: الشاشة تقرأ
                        # الكائن لا الصفّ، فغيابه هنا يجعلها تقول «لا يُعرف من
                        # أين جاء هذا التاريخ» عن تاريخ قُرئ من وقت الملف أو
                        # كتبه صاحب المكتبة بيده (قيس 00:40).
                        date_source=date_source,
                    ),
                )
                report.added += 1
                return

            if row["status"] == "trashed":
                # ملف في مسار صورة في السلة ليس ملفها: ملفها في Trash.
                # تحديث الصفّ منه كان يكتب بصمة صورة أخرى على سجلها،
                # ويُسقط مصغرتها (content_changed ⇒ _drop_thumbs)، ويترك
                # الصورة الجديدة غير مرئية بلا كلمة.
                blocked_by_trash.append(rel_path)
                return

            entry = self.entries.get(rel_path)
            # بصمة مفقودة (ترقية من library.json) ليست تغيّراً: لا شيء نقارنه
            content_changed = (
                digest is not None
                and row["content_hash"] is not None
                and digest != row["content_hash"]
            )
            if stat_changed or content_changed:
                # الملف تغيّر: نحدّث بصمته. الحالة تعود 'ok' إذا كان مفقوداً،
                # وكذلك إذا كان مخفياً: الإخفاء كان باباً في بناء أقدم (نموذج
                # الإزالة بخيار «احتفظ بالملف»)، وحُذف الباب في القرار 60 مع
                # مسار الاسترجاع. فصفٌّ مخفي عند مستخدم قديم ملفه ما زال في Data
                # يعود إلى المكتبة بدل أن يبقى مخفياً إلى الأبد بلا باب يُخرجه.
                status = "ok" if row["status"] in ("missing", "hidden") else row["status"]
                self.conn.execute(
                    "UPDATE items SET size = ?, mtime = ?, content_hash = ?,"
                    " status = ?, updated_at = ? WHERE rel_path = ?",
                    (stat.st_size, stat.st_mtime, digest, status, now, rel_path),
                )
                if entry is not None:
                    entry.size = stat.st_size
                    entry.mtime = stat.st_mtime
                    entry.content_hash = digest
                    entry.status = status
                report.changed += 1
                if content_changed:
                    # المصغرة والبطاقة تصفان الصورة السابقة، لا هذه.
                    self._drop_thumbs(rel_path, entry)
                    report.invalidated += 1
                    # والقص والتدوير والتسوية قياسات بكسل أُخذت على الصورة
                    # السابقة: تُطبَّق على صورة أخرى فتُظهر منطقة لا تخصّها.
                    # ولا سبيل للتمييز بين نسخة مصحّحة من الصورة نفسها وصورة
                    # أخرى بالاسم نفسه، والقاعدة الواحدة الصادقة خير من قاعدة
                    # تحاول التمييز بلا دليل. والقيمة تُقال، لا تُسقط صامتة.
                    if row["crop"] or row["rotate"] or row["angle"]:
                        report.cleared_edits += 1
                        if not report.cleared_edits_name:
                            report.cleared_edits_name = Path(rel_path).name
                        self.conn.execute(
                            "UPDATE items SET crop = NULL, rotate = 0, angle = 0"
                            " WHERE rel_path = ?",
                            (rel_path,),
                        )
                        if entry is not None:
                            entry.crop = None
                            entry.rotate = 0
                            entry.angle = 0
                        self.conn.execute(
                            "DELETE FROM thumb_failures WHERE rel_path = ?",
                            (rel_path,),
                        )
            elif row["status"] in ("missing", "hidden"):
                self.conn.execute(
                    "UPDATE items SET status = 'ok', updated_at = ? WHERE rel_path = ?",
                    (now, rel_path),
                )
                if entry is not None:
                    entry.status = "ok"

        with self.conn:
            run = run_batch(
                found.items(), lambda item: scan_one(*item), should_stop=should_stop
            )
            report.cancelled = run.cancelled
            for failure in run.failures:
                if isinstance(failure.error, FileNotFoundError):
                    # ملف اختفى بين سرده وقراءته: يُعدّ ويُتخطّى، لا فشل له سبب يُقال.
                    report.vanished += 1
                    continue
                report.failed += 1
                if not report.failure:
                    report.failure = failure.reason
                    report.failure_name = str(failure.item[0])

            # فقط الصور الحاضرة تصبح "مفقودة" عند غياب ملفها. المخفية ملفها
            # موجود، والمعلّبة (trashed) ملفها في السلة عن قصد.
            # فحص أُوقف في منتصفه لا يعرف بقية الملفات، فلا يعلّم شيئاً مفقوداً.
            gone = (
                []
                if report.cancelled
                else [
                    rel_path
                    for rel_path, row in rows.items()
                    if rel_path not in found
                    and row["status"] == "ok"
                    # صور مجلد لم يُقرأ ليست مفقودة: الفحص لم ينظر إليها.
                    and not any(
                        rel_path.startswith(f"{folder}/")
                        for folder in unreadable + unreadable_entries
                    )
                    and rel_path not in unreadable_entries
                ]
            )
            if gone:
                self.conn.executemany(
                    "UPDATE items SET status = 'missing', updated_at = ? WHERE rel_path = ?",
                    [(now, rel_path) for rel_path in gone],
                )
                for rel_path in gone:
                    entry = self.entries.get(rel_path)
                    if entry is not None:
                        entry.status = "missing"

            broken_thumbs = [
                rel_path
                for rel_path, row in rows.items()
                if row["thumb"] and not (self.root / row["thumb"]).exists()
            ]
            if broken_thumbs:
                self.conn.executemany(
                    "UPDATE items SET thumb = NULL, card = NULL, updated_at = ?"
                    " WHERE rel_path = ?",
                    [(now, rel_path) for rel_path in broken_thumbs],
                )
                for rel_path in broken_thumbs:
                    entry = self.entries.get(rel_path)
                    if entry is not None:
                        entry.thumb_path = None
                        entry.card_thumb = None

            # مصغرة بطاقة محذوفة وحدها: تُعاد صناعتها من المصغرة عند الطلب.
            broken_cards = [
                row["rel_path"]
                for row in self.conn.execute(
                    "SELECT rel_path, card FROM items WHERE card IS NOT NULL"
                )
                if not (self.root / row["card"]).exists()
            ]
            if broken_cards:
                self.conn.executemany(
                    "UPDATE items SET card = NULL, updated_at = ? WHERE rel_path = ?",
                    [(now, rel_path) for rel_path in broken_cards],
                )
                for rel_path in broken_cards:
                    entry = self.entries.get(rel_path)
                    if entry is not None:
                        entry.card_thumb = None

        # ما اختفى أثناء الفحص يُقال مرة واحدة، بعدد ومكان، وبما يفعل المستخدم
        # بعده؛ لا رسالة لكل ملف ولا صمت.
        if report.vanished:
            report.trouble = (
                f"اختفى {file_count(report.vanished)} بين سرده وقراءته فتُخطّي،"
                " ولم يُضف إلى المكتبة. أعد الفحص ليجده إن عاد."
            )
        if report.cleared_edits:
            line = (
                f"تغيّر محتوى {photo_count(report.cleared_edits)}، فأُسقط قصّها"
                " وتدويرها وتسويتها: كانت إعدادات تصف الصورة السابقة، ولو"
                " طُبّقت على الصورة الجديدة لأظهرت منطقة لا تخصّها. أوّلها:\n"
                "\u2066"
                + report.cleared_edits_name
                + "\u2069 أعد القص إن أردته."
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        if blocked_by_trash:
            line = (
                f"{file_count(len(blocked_by_trash))} في مجلد المكتبة مسارها محجوز"
                " لصورة في السلة، فلم تُضف. استرجع تلك الصورة من السلة أو احذفها"
                " نهائياً، ثم أعد الفحص:\n\u2066"
                + blocked_by_trash[0]
                + "\u2069"
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        if report.failed:
            # سطر واحد لكل فحص، لا سطر لكل صورة: ثلاث صور فاشلة تُقال مرة
            # واحدة بعددها وباسم أولها وسببه.
            line = (
                f"تعذّرت قراءة {photo_count(report.failed, accusative=True)} فتُخطّيت، ولم تتأثّر"
                " بقية الصور:\n\u2066"
                + report.failure_name
                + "\u2069 "
                + report.failure
                + ". أعد الفحص لتعيد المحاولة."
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        for lost_dir in lost:
            line = (
                "اختفى مجلد أثناء الفحص فتُخطّي مع ما فيه:\n\u2066"
                + lost_dir
                + "\u2069"
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        for folder in unreadable:
            line = (
                "مجلد في المكتبة لم يُقرأ أثناء الفحص، فلم تُفحص صوره ولم تُعلن"
                " مفقودة:\n\u2066"
                + folder
                + "\u2069 تأكّد من صلاحيات القراءة ثم أعد الفحص."
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        report.unreadable_dirs = unreadable
        if unreadable_entries:
            # سطر واحد لكل فحص، بعدده وباسم أوله. وآخر الجملة واحد في الحالتين
            # لأن الفعل المطلوب من الشخص واحد: صلاحيات القراءة ثم إعادة الفحص.
            line = (
                f"تعذّر فحص {file_count(len(unreadable_entries))} أثناء سرد"
                " المكتبة، فبقي على حاله ولم يُعلن مفقوداً:\n\u2066"
                + unreadable_entries[0]
                + "\u2069 تأكّد من صلاحيات القراءة ثم أعد الفحص."
            )
            report.trouble = (report.trouble + "\n" + line).strip()
        report.unreadable_entries = unreadable_entries
        if report.trouble:
            self.notices.append(report.trouble)
        report.lost_dirs = lost
        self.last_scan = report
        if not report.cancelled:
            # فحص أُوقف في منتصفه لا يشهد للمكتبة كلها: وقتُه لا يُكتب، وإلا
            # قال الشريط «فُحصت الساعة 3» عن نصف فحص.
            self._set_meta(
                self.LAST_SCAN_META, datetime.now().isoformat(sep=" ", timespec="seconds")
            )
            self.conn.commit()
        # الفحص يضيف صفوفاً ويغيّر تواريخ: العدّ المخزَّن لم يبقَ صادقاً.
        self._date_disagreements = None

        return report

    # -- الاستعلام --------------------------------------------------------

    def _where(
        self,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
        status: str = "ok",
    ) -> tuple[str, list]:
        clauses = ["status = ?"]
        params: list = [status]
        if category is not None:
            if category == "":
                clauses.append("folder = ''")
            else:
                # التصنيف يشمل مجلداته الفرعية، بمقارنة بادئة دقيقة بلا LIKE
                # حتى لا تتحول % أو _ في اسم المجلد إلى نمط.
                clauses.append("(folder = ? OR substr(folder, 1, ?) = ?)")
                params += [category, len(category) + 1, category + "/"]
        words = [word for word in query.lower().split() if word]
        if words:
            # شرط المطابقة واحد، ويستعمله الفرعان: الفهرس يقلّل الصفوف قبله ولا
            # يغيّر الجواب. وكان مكتوباً مرتين - نسخة للفهرس ونسخة للاحتياطي -
            # فاختلفتا: «c1» (محرفان) طابق بداية المقطع «c10» قبل بناء الفهرس
            # (5000 صورة في مكتبة 20 ألفاً) وصفراً بعده، لأن فهرس المحارف لا
            # يطابق أقل من ثلاثة. والسؤال الواحد لا يعطي جوابين.
            #
            # ثلاثة حقول، ولكل واحد شرطه: الاسم يُسأل دائماً (هو ما يُرى على
            # البطاقة)، والتاريخ يُسأل بكلمة تشبه تاريخاً، والمسار يُسأل دائماً
            # ببداية مقطع، ويُسأل كاملاً حين يبدو الاستعلام مساراً أو امتداداً.
            # والسؤال الذي كُتب يُجاب عن نفسه: «1» لا تطابق «d1/p.jpg» لأن
            # المقطع لا يبدأ بها، ولا تاريخها فيه.
            for word in words:
                # التاريخ يُبحث بكلمة تشبه تاريخاً، لا بكل رقم: «صورة 1» كانت
                # تطابق الصور كلها لأن تاريخها «2026-01-01» فيه 1 — فيضيع ما
                # كتبه صاحب المكتبة وسط نتائج لا علاقة لها به. والكلمة التي
                # تُسأل عن التاريخ هي رقمية بفواصل، أربعة محارف فأكثر («2026»،
                # «2026-09»، «09-01»).
                ask_date = looks_like_a_date(word)
                ask_path = looks_like_a_path(word)
                parts = []
                for variant in spelling_variants(word):
                    clause = "(instr(lower(name), ?) > 0"
                    params.append(variant)
                    if ask_date:
                        clause += " OR instr(lower(substr(date, 1, 16)), ?) > 0"
                        params.append(variant)
                    # المسار يُسأل دائماً ببداية مقطع، لا بكل جزء من نصّ: اسم
                    # مجلد («سفر»، «c10») يطابق صوره قبل أن يجهز فهرس البحث،
                    # كما يطابقها بعده. وكان يُسأل فقط إذا بدا الاستعلام مساراً،
                    # فالسؤال نفسه يعطي صفراً قبل الفهرس ومئات بعده (قيس 00:51:
                    # «src» صفر ثم 2000، و«c10» صفر ثم 100).
                    clause += " OR instr('/' || lower(rel_path), '/' || ?) > 0"
                    params.append(variant)
                    if ask_path:
                        clause += " OR instr(lower(rel_path), ?) > 0"
                        params.append(variant)
                    parts.append(clause + ")")
                clauses.append("(" + " OR ".join(parts) + ")")
            # والفهرس لا يُسأل إلا بما هو أوسع من الشرط نفسه، فلا يضيف ولا يحذف:
            # فهرس المحارف الثلاثة يجد كل نصّ فيه الكلمة - والشرط لا يقبل إلا
            # نصّاً فيه الكلمة أو مقطعاً يبدأ بها أو تاريخاً يبدأ بها، وكلها نصّ
            # فيه الكلمة. وأقل من ثلاثة محارف لا يطابقها الفهرس أصلاً، فيُترك
            # للشرط وحده. وحارس المساواة يقيس هذا ولا يفترضه.
            if self._search_ready and all(len(word) >= 3 for word in words):
                clauses.append(
                    "rowid IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)"
                )
                # كل كلمة بكل كتاباتها: ("أحمد" OR "احمد") AND ...
                params.append(
                    " AND ".join(
                        "("
                        + " OR ".join(
                            '"' + variant.replace('"', '""') + '"'
                            for variant in spelling_variants(word)
                        )
                        + ")"
                        for word in words
                    )
                )
        if exclude:
            clauses.append(
                "rel_path NOT IN (" + ",".join("?" for _ in exclude) + ")"
            )
            params += list(exclude)
        return " AND ".join(clauses), params

    def entries_for_paths(self, paths: list[str]) -> list[Entry]:
        """سجلات مسارات محسوبة سابقاً، بترتيبها. الواجهة لا تبني صفحة بنفسها."""
        if not paths:
            return []
        page, _total = self.page_of_paths(paths, 0, len(paths))
        return page

    def paths_in_view(
        self,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
    ) -> list[str]:
        """كل مسارات العرض الحالي، بلا صفحة: ما يعرضه الفلتر كله.

        الشبكة تعرض صفحة من 120 و«عرض المزيد» يضيف التالية، فمن يريد العمل
        على ما يراه يحتاج قائمة كاملة لا صفحة. والترتيب هو ترتيب الشبكة نفسه.
        """
        where, params = self._where(category, query, exclude)
        rows = self.conn.execute(
            f"SELECT rel_path FROM items WHERE {where} ORDER BY date DESC, rel_path ASC",
            params,
        )
        return [row[0] for row in rows]

    def query_page(
        self,
        offset: int = 0,
        limit: int = 120,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
    ) -> list[Entry]:
        """صفحة واحدة من النتائج، الأحدث أولاً، جاهزة للرسم."""
        where, params = self._where(category, query, exclude)
        rows = self.conn.execute(
            f"SELECT * FROM items WHERE {where} ORDER BY date DESC, rel_path ASC"
            " LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        )
        return [self.entry_from_row(row) for row in rows]

    def page_of_paths(
        self, paths: list[str], offset: int = 0, limit: int = 120
    ) -> tuple[list[Entry], int]:
        """صفحة من قائمة مسارات محسوبة سابقاً، وإجماليها.

        فلتر «بلا مصغرة» شرطه الملف على القرص، ولا يُسأل عنه SQL؛ فتُحسب
        مساراته مرة ثم تُقطَّع صفحات هنا بدل مسح الجدول في كل تمرير.
        """
        window = paths[int(offset) : int(offset) + int(limit)]
        return self._rows_for_paths(window), len(paths)

    def page_with_total(
        self,
        offset: int = 0,
        limit: int = 120,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
    ) -> tuple[list[Entry], int]:
        """صفحة وإجماليها. عند وجود فلتر انتقائي يُحسبان في استعلام واحد.

        بلا فلتر يكون العدّ رخيصاً (فهرس) والمسح الكامل للعدّ داخل نفس
        الاستعلام مكلفاً، فالمسار السريع يبقى استعلامين. ومع بحث أو استثناء
        يكون المسح هو التكلفة نفسها، فحساب العدّ معه يوفّر مسحاً كاملاً ثانياً.
        """
        # الصفحة والعدّ من لقطة واحدة: بينهما يكتب خيط الفحص أو الإفراغ على
        # اتصاله، فكانت الصفحة تعرض 119 تحت عدّ يقول 120.
        with self._read_snapshot():
            if query.strip() or exclude:
                paths = self.filtered_paths(category, query, exclude)
                window = paths[int(offset) : int(offset) + int(limit)]
                return (self._rows_for_paths(window), len(paths))
            rows = self.query_page(offset, limit, category, query, exclude)
            return (rows, self.count_matching(category, query, exclude))

    @contextlib.contextmanager
    def _read_snapshot(self):
        """قراءة متّسقة: كل ما يُقرأ داخلها يرى الحالة نفسها.

        في WAL معاملة قراءة تعطي لقطة ثابتة. لا تُستعمل للكتابة: تُغلق بالتراجع
        لأنها لم تكتب شيئاً.
        """
        conn = self.conn
        if conn.in_transaction:
            # داخل معاملة قائمة لا تُفتح ثانية: SQLite يرفض، وصاحب المعاملة
            # هو من يقرّر متى تُغلق.
            yield conn
            return
        conn.execute("BEGIN")
        try:
            yield conn
        finally:
            conn.rollback()

    def _change_stamp(self) -> tuple[int, int]:
        """بصمة تغيّر نتيجة البحث: كتابات هذا الاتصال وكتابات غيره.

        ``total_changes`` يعدّ ما كتبه هذا الاتصال وحده. خيط الفحص وخيط الإفراغ
        وخيط المصغرات يكتبون على اتصالهم، فلا يتحرّك العدّاد هنا، فكانت صفحة
        تُعاد من الذاكرة بعد أن تغيّرت النتائج: صور صارت في السلة تبقى معروضة،
        وصورة أضافها الفحص لا تظهر. ``data_version`` يتغيّر عند كل إيداع من
        اتصال آخر، وثمنه 2.5 ميكروثانية.
        """
        row = self.conn.execute("PRAGMA data_version").fetchone()
        return (self.conn.total_changes, int(row[0]) if row is not None else 0)

    def filtered_paths(
        self,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
    ) -> list[str]:
        """مسارات النتائج بالترتيب. المسح الكامل يُدفع مرة واحدة لكل بحث.

        كل صفحة تمرير كانت تعيد مسح الجدول كله لأن instr على نص لا يستخدم
        فهرساً؛ ومع بحث من كلمتين صار المسح الواحد مئتي مللي ثانية. حفظ
        المسارات يجعل الصفحة الثانية والرسم المتكرر بلا مسح.
        """
        key = (category, query, tuple(exclude or ()))
        stamp = self._change_stamp()
        cached = self._filtered_cache
        if cached is not None and cached[0] == key and cached[1] == stamp:
            return cached[2]
        where, params = self._where(category, query, exclude)
        rows = self.conn.execute(
            f"SELECT rel_path FROM items WHERE {where}"
            " ORDER BY date DESC, rel_path ASC",
            params,
        ).fetchall()
        paths = [row["rel_path"] for row in rows]
        self._filtered_cache = (
            (key, stamp, paths) if len(paths) <= self.SEARCH_CACHE_LIMIT else None
        )
        return paths

    def _rows_for_paths(self, paths: list[str]) -> list[Entry]:
        """سجلات المسارات المعطاة بنفس ترتيبها، بقراءة بالمفتاح لا بمسح."""
        if not paths:
            return []
        placeholders = ",".join("?" * len(paths))
        rows = {
            row["rel_path"]: row
            for row in self.conn.execute(
                f"SELECT * FROM items WHERE rel_path IN ({placeholders})", paths
            )
        }
        return [self.entry_from_row(rows[path]) for path in paths if path in rows]

    def count_matching(
        self,
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
        status: str = "ok",
    ) -> int:
        """عدد النتائج المطابقة دون جلبها."""
        where, params = self._where(category, query, exclude, status)
        row = self.conn.execute(
            f"SELECT COUNT(*) AS total FROM items WHERE {where}", params
        ).fetchone()
        return int(row["total"]) if row else 0

    def count_selected_in_view(
        self,
        rel_paths: list[str],
        category: str | None = None,
        query: str = "",
        exclude: list[str] | None = None,
        status: str = "ok",
    ) -> int:
        """كم صورة من المحدد داخل العرض الحالي (تصنيف + بحث + استثناءات).

        يحتاجها الشريط والتحذير ليَقولا كم صورة سيُلمس وهي خارج ما يراه
        المستخدم الآن. العدّ استعلام واحد لكل دفعة، لا استعلام لكل صورة.
        """
        if not rel_paths:
            return 0
        where, params = self._where(category, query, exclude, status)
        total = 0
        batch = 400
        for start in range(0, len(rel_paths), batch):
            chunk = rel_paths[start : start + batch]
            marks = ",".join("?" * len(chunk))
            row = self.conn.execute(
                f"SELECT COUNT(*) AS total FROM items WHERE {where}"
                f" AND rel_path IN ({marks})",
                (*params, *chunk),
            ).fetchone()
            total += int(row["total"]) if row else 0
        return total

    def count(self, status: str = "ok") -> int:
        """عدد السجلات بحالة معيّنة، دون بناء قائمة مرتبة."""
        row = self.conn.execute(
            "SELECT COUNT(*) AS total FROM items WHERE status = ?", (status,)
        ).fetchone()
        return int(row["total"]) if row else 0

    def all_entries(self) -> list[Entry]:
        """كل الصور الموجودة مرتبة من الأحدث إلى الأقدم."""
        rows = self.conn.execute(
            "SELECT * FROM items WHERE status = 'ok' ORDER BY date DESC, rel_path ASC"
        )
        return [self.entry_from_row(row) for row in rows]

    def entry_for_path(self, path: Path) -> Entry | None:
        """السجل المطابق لملف على القرص، إن كان داخل Data ومسجلاً."""
        try:
            rel_path = Path(path).resolve().relative_to(self.data_dir.resolve()).as_posix()
        except ValueError:
            # الملف ليس داخل Data: لا سجل له في هذا الفهرس، وهذا جواب لا خطأ.
            return None
        return self.entries.get(rel_path)

    folder_of = staticmethod(folder_of)

    def categories(self) -> list[str]:
        """كل مجلدات Data كتصنيفات، بما فيها الفارغة، والجذر إن احتوى صوراً.

        استعلام واحد بدل ثلاثة: DISTINCT يعيد المجلد الجذري كقيمة "" إذا كان
        فيه صور، فلا حاجة إلى استعلام EXISTS منفصل.
        """
        categories = set(self._dirs)
        for row in self.conn.execute(
            "SELECT DISTINCT folder FROM items WHERE status = 'ok'"
        ):
            categories.add(row["folder"])
        return sorted(categories, key=lambda value: (value != "", value.lower()))

    def category_counts(self) -> dict[str, int]:
        """عدد الصور الموجودة في كل تصنيف (بما في ذلك المجلدات الفرعية)."""
        counts: dict[str, int] = {}
        for row in self.conn.execute(
            "SELECT folder, COUNT(*) AS total FROM items WHERE status = 'ok'"
            " GROUP BY folder"
        ):
            folder = row["folder"]
            if not folder:
                counts[""] = counts.get("", 0) + row["total"]
                continue
            parts = folder.split("/")
            for depth in range(1, len(parts) + 1):
                key = "/".join(parts[:depth])
                counts[key] = counts.get(key, 0) + row["total"]
        return counts

    def search(self, query: str, category: str | None = None) -> list[Entry]:
        """بحث نصي في الاسم والتاريخ والمسار ضمن تصنيف محدد أو الكل."""
        where, params = self._where(category, query)
        rows = self.conn.execute(
            f"SELECT * FROM items WHERE {where} ORDER BY date DESC, rel_path ASC",
            params,
        )
        return [self.entry_from_row(row) for row in rows]

    # -- العمليات ---------------------------------------------------------

    def add_image(
        self,
        source: Path,
        name: str,
        date: datetime,
        category: str | None = None,
        time_known: bool = True,
        *,
        date_source: str,
    ) -> Entry:
        """ينسخ الصورة إلى Data (إن كانت خارجها) ويسجّلها في الفهرس.

        إذا حُدد تصنيف تُوضع الصورة داخله، وإلا تُوضع في مجلد اليوم.

        و``date_source`` إلزامي بلا افتراضي: الصفّ يقول من أين جاء تاريخه،
        والمنادي وحده يعرف. وكان مكتوباً ``name`` بحجّة أن اسم الملف يُبنى من
        هذا التاريخ - وهذا سؤال آخر: بناء الاسم من التاريخ لا يجعل التاريخ
        مقروءاً من الاسم. فصورة اسمها بلا تاريخ، تاريخها وقت ملفها، كانت
        تُسجَّل «مقروءاً من الاسم» - واسمها كتبه البرنامج من ذلك التاريخ نفسه،
        فصار الادّعاء دائرياً.
        """
        self._refuse_when_read_only()
        source = Path(source).resolve()
        data_root = self.data_dir.resolve()

        rel_path: str | None = None
        try:
            rel_path = source.relative_to(data_root).as_posix()
        except ValueError:
            # الصورة خارج Data: ننسخها إلى التصنيف المطلوب أو مجلد اليوم
            if category is not None:
                target_dir = (
                    self.data_dir / Path(category)
                    if category.strip("/")
                    else self.data_dir
                )
            else:
                target_dir = self.data_dir / day_folder(date)
            target_dir.mkdir(parents=True, exist_ok=True)
            # بلا وقت معروف لا يُكتب 000000 في اسم الملف: اسم يبدو كمنتصف ليل
            stem = f"{date:%Y-%m-%d_%H%M%S}" if time_known else f"{date:%Y-%m-%d}"
            extension = source.suffix.lower() or ".jpg"
            destination = target_dir / f"{stem}{extension}"
            counter = 2
            while destination.exists():
                destination = target_dir / f"{stem}_{counter}{extension}"
                counter += 1
            shutil.copy2(source, destination)
            rel_path = destination.relative_to(self.data_dir).as_posix()

        clean_name = name.strip() or Path(rel_path).stem
        entry = self.entries.get(rel_path)
        destination = self.data_dir / Path(rel_path)
        try:
            stat = destination.stat()
            size, mtime = stat.st_size, stat.st_mtime
        except OSError:
            size, mtime = 0, 0.0

        if entry is None:
            digest = file_hash(destination)
            self._insert_entry(
                rel_path,
                clean_name,
                date,
                content_hash=digest,
                size=size,
                mtime=mtime,
                time_known=time_known,
                date_source=date_source,
            )
            self.conn.commit()
            entry = Entry(
                rel_path=rel_path,
                name=clean_name,
                date=date,
                path=destination,
                content_hash=digest,
                size=size,
                mtime=mtime,
                time_known=time_known,
                # كما في الصفّ: الشاشة تقرأ الكائن، وغياب المصدر منها يقول
                # «لا يُعرف» عن تاريخ كتبه صاحب المكتبة بيده (قيس 00:40).
                date_source=date_source,
            )
            dict.__setitem__(self.entries, rel_path, entry)
        else:
            # الكتابة أولاً: صورة موجودة أعادها صاحبها باسم وتاريخ جديدين،
            # وفهرس مشغول كان يترك الاسم والتاريخ الجديدين في الذاكرة وحدها.
            self._touch(rel_path, name=clean_name, date=date.isoformat(sep=" "))
            entry.name = clean_name
            entry.date = date
            self.conn.commit()
        return entry

    def correct_dates(
        self,
        entries: list[Entry],
        *,
        from_name: bool = False,
        date: datetime | None = None,
        time_known: bool = True,
        source: str | None = None,
    ) -> DateReport:
        """يصحّح تاريخ مجموعة: من أسمائها، أو من بيانات صورها، أو من وقت
        ملفاتها، أو بتاريخ واحد كتبه صاحبها.

        ويعيد ما غُيّر فعلاً لا ما كان مرشَّحاً للتغيير: صورة اسمها بلا تاريخ
        لا تُكتب، وصورة تاريخها هو التاريخ المطلوب لا تُعدّ متغيّرة. والفرق
        بين «صُحّح المحدَّد» و«صُحّح 412 من 400» هو ما يجعل الرسالة قابلة
        للتحقق.

        وكل صورة على حِدتها: واحدة تفشل تُسمّى ويُقال سببها ويكمل الباقي.
        """
        self._refuse_when_read_only()
        report = DateReport(planned=len(entries))

        def one(entry: Entry) -> None:
            if from_name:
                parts = parse_timestamp_parts(Path(entry.rel_path).stem)
                if parts is None:
                    report.skipped += 1
                    return
                wanted, known = parts
                chosen = "name"
            elif source == "exif":
                if not file_is_there(entry):
                    report.gone.append(entry)
                    return
                # الصورة تقول متى التُقطت: ساعة معروفة، وتُنسب إليها
                taken = exif_taken_at(entry.path)
                if taken is None:
                    report.skipped += 1
                    return
                wanted, known, chosen = taken, True, "exif"
            elif source == "mtime":
                if not file_is_there(entry):
                    report.gone.append(entry)
                    return
                # وقت النسخ ليس ساعة تصوير: التاريخ بلا ساعة
                try:
                    wanted = datetime.fromtimestamp(entry.path.stat().st_mtime)
                except OSError:
                    report.gone.append(entry)
                    return
                known, chosen = False, "mtime"
            else:
                if date is None:  # pragma: no cover - الواجهة لا تسمح به
                    raise UserFacingValueError("لا تاريخ مطلوب")
                wanted, known, chosen = date, time_known, DATE_SOURCE_USER
            row = self.row(entry.rel_path)
            if (
                row is not None
                and row["date"] == wanted.isoformat(sep=" ")
                and bool(row["time_known"]) == bool(known)
            ):
                report.unchanged += 1
                return
            # المصدر يتبع من أين جاء التاريخ: الاسم، أو الصورة، أو وقت
            # الملف، أو يده. ولا يُنسب إلى يده ما لم يكتبه.
            self.set_date(entry, wanted, known, chosen)
            report.changed += 1
            report.done.append(entry)

        run = run_batch(entries, one)
        report.failed = len(run.failures)
        if run.failures:
            # الاسم لا ``str(entry)``: كان السطر يعرض تفريغ dataclass كاملاً
            # (المسار والبصمة والطابع الزمني) في وجه صاحب المكتبة.
            report.failure_name = getattr(run.failures[0].item, "name", "")
            report.failure = run.failures[0].reason
        return report

    def reread_date(self, entry: Entry) -> datetime:
        """يقرأ التاريخ من اسم الملف من جديد (إجراء صريح فقط).

        واسمٌ بلا تاريخ: وقت الملف بديلٌ عن التاريخ لا تاريخ تصوير، وساعته
        ليست ساعة التقاط - فتُكتب مع ``time_known=False``، كما يكتبها الاستيراد
        بالمصدر نفسه. وكُتبت هنا «معلومة الوقت» مرة، فكان الصفّ يقول إن ساعته
        معروفة بعد أن قُرئت من وقت النسخ. (لا يصل إليها زرٌّ في الواجهة اليوم،
        لأن الزرّ لا يُعرض إلا إذا كان في الاسم تاريخ - لكنها دالة عامة،
        وأول مستدعٍ جديد كان سيرث الادّعاء.)

        وإن تعذّرت قراءة وقت الملف فلا يُكتب شيء: نسبة تاريخ قديم إلى مصدر
        «mtime» ادّعاء عن مصدر لم يأتِ منه، والخطأ يُقال بدل أن يُخزَّن.
        """
        self._refuse_when_read_only()
        parts = parse_timestamp_parts(Path(entry.rel_path).stem)
        if parts is not None:
            parsed, time_known = parts
            self.set_date(entry, parsed, time_known, "name")
            return parsed
        try:
            parsed = datetime.fromtimestamp(entry.path.stat().st_mtime)
        except OSError as error:
            raise UserFacingValueError(
                "لا تاريخ في اسم الملف، وتعذّرت قراءة وقت الملف، فلم يتغيّر التاريخ"
            ) from error
        self.set_date(entry, parsed, False, "mtime")
        return parsed

    def _clean_category(self, name: str) -> str:
        """اسم التصنيف كما سيصير مساراً: يُنقّى ويُفحص قبل أن يلمس القرص.

        اسم التصنيف يصير مجلداً على القرص، فقواعده قواعد اسم ملف: ما يصلح
        مفتاحاً في الفهرس قد لا يصلح مجلداً. مكان واحد، فالإنشاء وإعادة التسمية
        يمرّان من الفحص نفسه.
        """
        clean = name.strip().replace("\\", "/").strip("/")
        parts = [part.strip() for part in clean.split("/") if part.strip()]
        if not parts:
            raise UserFacingValueError("اكتب اسماً للتصنيف")
        for part in parts:
            if not is_safe_file_name(part):
                raise UserFacingValueError(
                    "اسم التصنيف لا يصلح مجلداً: لا يُستخدم فيه : أو * أو ? أو < "
                    "أو > أو |، ولا ينتهي بنقطة أو مسافة، ولا يكون اسماً محجوزاً "
                    "مثل CON أو NUL."
                )
        return "/".join(parts)

    def create_category(self, name: str) -> str:
        """ينشئ مجلد تصنيف جديداً داخل Data ويعيد مساره النسبي."""
        self._refuse_when_read_only()
        rel_path = self._clean_category(name)
        (self.data_dir / Path(rel_path)).mkdir(parents=True, exist_ok=True)
        if rel_path not in self._dirs:
            self._dirs.append(rel_path)
        return rel_path

    def rename_category(self, old: str, new: str) -> int:
        """يعيد تسمية تصنيف: المجلد وكل صفوف الفهرس في معاملة واحدة.

        الاسم مسار على القرص، فإعادة التسمية نقل حقيقي. والترتيب مقصود: يُنقل
        المجلد، ثم تُنقل مصغّراته، ثم يُكتب الفهرس مرة واحدة؛ وإن فشل أي خطوة
        يُعاد المجلد ومصغّراته إلى أسمائها القديمة. الحاصل أن انقطاعاً في المنتصف
        يترك الاسم القديم أو الجديد، ولا يترك نصف تسمية.

        يعيد عدد الصور التي تغيّر مسارها.
        """
        self._refuse_when_read_only()
        old = old.strip().strip("/")
        if not old:
            raise UserFacingValueError("الجذر ليس تصنيفاً يُعاد تسميته")
        target_rel = self._clean_category(new)
        if target_rel == old:
            return 0
        source = self.data_dir / Path(old)
        target = self.data_dir / Path(target_rel)
        # الدليل على انقطاع سابق: المجلد القديم ليس هناك والمجلد الجديد هناك.
        resumed = not source.exists() and target.exists()
        if source.exists() and target.exists():
            # دمج مجلدين بلا قرار إنسان يخلط صوراً في تصنيف لم يطلبه أحد.
            raise UserFacingValueError(
                f"يوجد مجلدان بالاسمين «{old}» و«{target_rel}»، فلا يُدمجان بلا قرار منك"
            )
        if source.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            # نقل واحد ذرّي: ينجح أو لا يغيّر شيئاً. وبعده الصور كلها في
            # المسار الجديد، والمشتقات وصفوف الفهرس ما زالت على القديم.
            source.rename(target)
        elif not target.exists():
            raise UserFacingValueError(f"لا يوجد تصنيف اسمه «{old}»")

        rows = list(
            self.conn.execute(
                "SELECT rel_path, thumb, card, fit, status FROM items"
                " WHERE folder = ? OR folder LIKE ?",
                (old, old + "/%"),
            )
        )
        report = RenameReport(planned=len(rows), resumed=resumed)
        moves: list[list[str | None]] = []

        def rename_one(row: object) -> None:
            """صورة واحدة: يُقرأ القرص والفهرس معاً، ثم يُقرَّر من الحاصل.

            كل خطوة تُقرَّر مما هو على القرص الآن لا مما نواه المحاول السابق:
            ملف في القديم يُنقل، وملف في الجديد صفّه ما زال قديماً يُصحَّح صفّه
            وحده، وملف في الاثنين لا يُخمَّن أيّهما.
            """
            old_rel = str(row["rel_path"])  # type: ignore[index]
            new_rel = target_rel + old_rel[len(old) :]
            file_old = self.data_dir / old_rel
            file_new = self.data_dir / new_rel
            if file_new.exists() and file_old.exists():
                raise UserFacingValueError(
                    f"الصورة «{Path(old_rel).name}» موجودة في المسارين، فلا يُخمَّن أيّهما"
                )
            was_gone = False
            if file_new.exists():
                report.already += 1
            elif file_old.exists():
                file_new.parent.mkdir(parents=True, exist_ok=True)
                file_old.rename(file_new)
                report.moved += 1
            else:
                # لا ملف في القديم ولا في الجديد: الملف ذهب. الصفّ ينتقل مع
                # التصنيف لأن الفهرس بيانات، والملف لا يُنقل لأنه ليس هناك.
                # وإسقاط التسمية كلها هنا كان يجعل تصنيفاً فيه صورة غائبة
                # تصنيفاً لا يُعاد تسميته أبداً.
                report.gone.append(old_rel)
                was_gone = True

            thumb_rel = row["thumb"]  # type: ignore[index]
            new_thumb = self.thumbnail_path_for(new_rel)
            thumb_after = self._derived_after_move(thumb_rel, new_thumb)
            new_card, new_fit, _carried = self._carry_derived(
                old_rel, new_rel, row["card"], row["fit"]  # type: ignore[index]
            )
            with self.conn:
                now = datetime.now().isoformat(sep=" ", timespec="seconds")
                # والحالة تُقال كما قيست: صفٌّ ملفه غاب الآن ليس «سليماً»،
                # وإلا ادّعت المكتبة صورة لم تجدها. وما ليس «ok» يُترك كما هو
                # (صفٌّ في السلة ملفه في السلة، لا في Data).
                row_status = str(row["status"])  # type: ignore[index]
                new_status = (
                    "missing" if (was_gone and row_status == "ok") else row_status
                )
                self.conn.execute(
                    "UPDATE items SET rel_path = ?, folder = ?, thumb = ?,"
                    " card = ?, fit = ?, status = ?, updated_at = ? WHERE rel_path = ?",
                    (
                        new_rel,
                        folder_of(new_rel),
                        thumb_after,
                        new_card,
                        new_fit,
                        new_status,
                        now,
                        old_rel,
                    ),
                )
                self.conn.execute(
                    "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                    (new_rel, old_rel),
                )
                # وسجلّا الفشل معهما: إعادة تسمية تصنيف تغيّر مسار كل صورة فيه،
                # وترك السجلّ على المسار القديم يحرم أوّل صورة تسكنه من
                # مصغرتها، وهي العاقبة نفسها المقيسة في النقل.
                self._carry_failure_records(old_rel, new_rel)
            moves.append([old_rel, new_rel, thumb_after, new_card, new_fit])

        # العقد في ``run_batch``: صورة واحدة تفشل تُسمّى ويُقال سببها، ويكمل
        # النقل على الباقي. وكان التراجع الشامل قبلها يترك - لو فشل هو نفسه -
        # مجلداً باسم جديد وصفوفاً بأسماء قديمة.
        run = run_batch(rows, rename_one)
        report.failed = len(run.failures)
        if run.failures:
            report.failure = run.failures[0].reason
            report.failure_name = Path(
                str(run.failures[0].item["rel_path"])  # type: ignore[index]
            ).name
        self.last_rename = report
        self._renamed_paths(old, target_rel, moves)
        if report.failed:
            # ما بقي في القديم يُقال بعدد: إعادة التسمية تكمل في المرة التالية
            # من حيث توقفت، لأن كل خطوة تُقرأ من القرص.
            raise UserFacingValueError(
                f"تعذّرت إعادة تسمية {photo_count(report.failed, accusative=True)} من"
                f" {photo_count(report.planned, accusative=True)}، أوّلها «{report.failure_name}»:"
                f" {report.failure}. أعد المحاولة لتكمل الباقي"
            )
        return report.moved + report.already

    def _renamed_paths(
        self,
        old: str,
        target_rel: str,
        moves: list[list[str | None]],
    ) -> None:
        """يتبع القرص في الذاكرة: نفس الكائنات بمسارات جديدة، بلا إعادة فحص."""
        for move in moves:
            old_rel, new_rel, thumb, card, fit = move
            if old_rel is None or new_rel is None:
                continue
            entry = dict.get(self.entries, old_rel)
            if entry is None:
                continue
            dict.__delitem__(self.entries, old_rel)
            entry.rel_path = new_rel
            entry.path = self.data_dir / Path(new_rel)
            entry.thumb_path = self.thumbnail_path_for(new_rel) if thumb else None
            entry.card_thumb = (self.root / card) if card else None
            entry.fit_view = (self.root / fit) if fit else None
            dict.__setitem__(self.entries, new_rel, entry)
        renamed = {
            move[0]: move[1] for move in moves if move[0] is not None and move[1] is not None
        }
        for group in self.duplicate_groups:
            for index, rel_path in enumerate(group):
                if rel_path in renamed:
                    group[index] = renamed[rel_path]
        self._dirs = sorted(
            {
                target_rel + path[len(old) :]
                if path == old or path.startswith(old + "/")
                else path
                for path in self._dirs
            }
        )

    def delete_category(
        self,
        category: str,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> TrashReport:
        """يحذف تصنيفاً: صوره إلى سلة البرنامج، والمجلد بعده إن صار فارغاً.

        الحذف لا يمحو صورة: كل صورة تحته تذهب إلى السلة حيث التراجع قائم، ثم
        تُزال المجلدات الفارغة فقط. ملف ليس صورة يبقى، ويبقى مجلده معه: هذا
        الحذف يتعامل مع مكتبة الصور، لا مع قرص المستخدم.

        تصنيف فيه تصنيفات فرعية يُعامل كتصنيف واحد: كل صوره تُعدّ وتُنقل، لأن
        إبقاء الفرعيّات بلا أب يترك تصنيفات لا يعرفها الشريط الجانبي.
        """
        self._refuse_when_read_only()
        category = category.strip().strip("/")
        if not category:
            raise UserFacingValueError("الجذر ليس تصنيفاً يُحذف")
        folder = self.data_dir / Path(category)
        entries = [
            entry
            for entry in self.all_entries()
            if entry.rel_path.startswith(category + "/")
        ]
        report = self.trash_entries(
            entries, progress=progress, should_stop=should_stop
        )
        if report.cancelled:
            return report
        if folder.is_dir():
            for path in sorted(
                folder.rglob("*"), key=lambda item: len(item.parts), reverse=True
            ):
                if path.is_dir():
                    # مجلد لم يفرغ (فيه ملف ليس صورة، أو مقفول): يبقى. الصور
                    # كلها في السلة بالفعل، وإسقاط الحذف كله من أجل مجلد فارغ
                    # لا يخدم أحداً.
                    with contextlib.suppress(OSError):
                        path.rmdir()
            # المجلد الأب نفسه: يبقى إن لم يفرغ، وهذا ما يجب أن يحدث.
            with contextlib.suppress(OSError):
                folder.rmdir()
        self._dirs = sorted(
            path
            for path in self._dirs
            if path != category and not path.startswith(category + "/")
        )
        return report

    def category_tree(self) -> list[CategoryNode]:
        """التصنيفات شجرة لا قائمة: كل عقدة مسارها وأبناؤها المباشرون.

        الشريط الجانبي كان يعرض المسارات مسطّحة، فـ«طبيعة/جبال» بطاقة مستقلة عن
        «طبيعة» بلا أب. الشجرة تُبنى من المسارات نفسها، فلا جدول جديد ولا عمود
        جديد: الأب هو ما قبل آخر شرطة. وأب لم يُنشأ مجلدُه (بقيت صورته الوحيدة
        في الفرع) يظهر عقدة أيضاً، وإلا صار الفرع يتيماً لا يُرى.
        """
        children: dict[str, list[str]] = {}
        known: set[str] = set()
        for category in self.categories():
            if not category:
                continue
            known.add(category)
            parent = category.rpartition("/")[0]
            if parent:
                known.add(parent)
                children.setdefault(parent, []).append(category)

        def build(path: str) -> CategoryNode:
            return CategoryNode(
                path=path,
                children=[
                    build(child) for child in sorted(children.get(path, []))
                ],
            )

        roots = sorted(path for path in known if "/" not in path)
        return [build(root) for root in roots]

    def _derived_after_move(
        self, rel_value: str | None, target: Path
    ) -> str | None:
        """ملف مشتق بعد نقل صورته: يُنقل إن كان في مكانه القديم، ويُبقى ما انتقل.

        الفرق بين هذا وبين «انقل إن وُجد»: إعادة التسمية قد تكون انقطعت بعد
        نقل الملف وقبل كتابة الصفّ، فالدورة التالية تجد الملف في مكانه الجديد
        ولا شيء يقوله لها إنه هو. ترك الصفّ يشير إلى القديم يعني مصغرة تُبنى
        من جديد بلا سبب، أو بطاقة تُفقد.
        """
        if not rel_value:
            return None
        old_path = self.root / rel_value
        if old_path.exists() and old_path != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                old_path.rename(target)
            return self._thumb_rel(target)
        if target.exists():
            return self._thumb_rel(target)
        return None

    def _carry_derived(
        self, old_rel: str, new_rel: str, card_rel: str | None, fit_rel: str | None
    ) -> tuple[str | None, str | None, list[tuple[Path, Path]]]:
        """ينقل بطاقة الصورة ومصغرتها الكاملة إلى أسماء المسار الجديد.

        اسمهما مشتق من اسم المصغرة، وهو مشتق من المسار: تركهما في مكانهما
        يبقي في Thumbnails ملفات لا تخصّ صورة، ويترك الفهرس يشير إلى اسم لا
        علاقة له بالمسار الجديد. ويعيد (البطاقة، العرض الكامل، الحركات)،
        والحركات تُعكس كما هي إن فشلت كتابة الفهرس.
        """
        moves: list[tuple[Path, Path]] = []
        new_card = card_rel
        old_card = (self.root / card_rel) if card_rel else None
        if old_card is not None:
            if not old_card.exists():
                # عمود يشير إلى ملف غير موجود: يُترك فارغاً ليُبنى من المصغرة.
                # إلا أن يكون قد انتقل في محاولة سابقة انقطعت بعد النقل وقبل
                # كتابة الصفّ، فتُتبع البطاقة إلى مكانها الجديد.
                target_card = card_path_of(self.thumbnail_path_for(new_rel))
                if target_card is not None and target_card.exists():
                    new_card = self._thumb_rel(target_card)
                else:
                    new_card = None
            else:
                target = card_path_of(self.thumbnail_path_for(new_rel))
                if target is not None and target != old_card:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(old_card), str(target))
                    moves.append((old_card, target))
                    new_card = self._thumb_rel(target)
        new_fit = fit_rel
        if fit_rel is not None and not (self.root / fit_rel).exists():
            # كما في البطاقة: المصغرة الكاملة قد تكون انتقلت في محاولة سابقة.
            if self.fit_thumbnail_path_for(new_rel).exists():
                new_fit = self._thumb_rel(self.fit_thumbnail_path_for(new_rel))
            else:
                new_fit = None
        old_fit = self.fit_thumbnail_path_for(old_rel)
        new_fit_path = self.fit_thumbnail_path_for(new_rel)
        sources: list[Path] = []
        if old_fit.parent.exists():
            sources = [
                old_fit,
                *sorted(old_fit.parent.glob(f"{old_fit.stem}-*{old_fit.suffix}")),
            ]
        for source in sources:
            if not source.exists():
                continue
            destination = new_fit_path.with_name(
                new_fit_path.stem + source.name[len(old_fit.stem) :]
            )
            if destination == source:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            moves.append((source, destination))
            if fit_rel is not None and (self.root / fit_rel) == source:
                new_fit = self._thumb_rel(destination)
        return new_card, new_fit, moves

    def identical_photo_in(self, entry: Entry, category: str) -> str | None:
        """مسار ملف في التصنيف الهدف بمحتوى هذه الصورة نفسها، أو None.

        النقل إلى تصنيف فيه الصورة نفسها ليس نقلاً: يُنشئ نسخة ثانية على
        القرص باسم آخر، فتظهر «مكرّرة» بعد أسبوع ولا يعرف صاحبها من أين جاءت.
        والمقارنة بالبصمة نفسها التي يعرف بها البرنامج التكرار (حجم + أول
        128 كيلوبايت)، فلا يفترق حكمان على صورتين.
        """
        category = category.strip("/")
        target_dir = self.data_dir / Path(category) if category else self.data_dir
        candidate = target_dir / entry.path.name
        if candidate == entry.path or not candidate.exists():
            return None
        row = self.row(entry.rel_path)
        mine = (row["content_hash"] if row is not None else None) or file_hash(
            entry.path
        )
        if not mine:
            return None
        theirs = file_hash(candidate)
        if not theirs or theirs != mine:
            return None
        return candidate.relative_to(self.data_dir).as_posix()

    def move_to_category(self, entry: Entry, category: str) -> Entry:
        """ينقل ملف الصورة (ومصغرتها) إلى تصنيف آخر ويحدّث الفهرس.

        والاسم المشغول يُفحص قبل كل شيء: إن كان فيه الصورة نفسها فالنقل يُنتج
        نسخة مكرّرة بصمت، فيُرفض ويُقال الاسم الموجود. وإن كان فيه صورة أخرى
        فالملف يُنقل باسم جديد ويبقى الموجود كما هو.
        """
        self._refuse_when_read_only()
        category = category.strip("/")
        twin = self.identical_photo_in(entry, category)
        if twin is not None:
            raise UserFacingValueError(
                f"الصورة نفسها موجودة في «{category or 'الجذر'}» باسم"
                f" {Path(twin).name}، فلم تُنقل"
            )
        target_dir = self.data_dir / Path(category) if category else self.data_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        target = target_dir / entry.path.name
        counter = 2
        # الاسم مشغول في الفهرس كما هو مشغول على القرص: صفٌّ اسمه اسم الهدف -
        # ملفّه غائب (missing) أو في السلة (trashed) - لا يمنع كتابة ملف، لكنه
        # يمنع صفّاً ثانياً فيه، فالمسار مفتاح أساسي. والفحص على القرص وحده
        # كان يترك النقل يرفع UNIQUE constraint failed بعد أن نُقل الملف، فيُعاد
        # برسالة داخلية لا مخرج فيها، ولا يستطيع صاحب الصورة نقلها إلى ذلك
        # التصنيف أبداً - والاسم الحرّ موجود بجواره (قيس 19:33).
        while (
            target.exists()
            or self.row(target.relative_to(self.data_dir).as_posix()) is not None
        ) and target != entry.path:
            target = target_dir / f"{entry.path.stem}_{counter}{entry.path.suffix}"
            counter += 1

        if target == entry.path:
            return entry

        old_rel_path = entry.rel_path
        new_rel_path = target.relative_to(self.data_dir).as_posix()
        # ما يُنقل يُقرأ من الصف لا من الكائن الممرَّر: الشاشات تحمل نسخاً من
        # السجل، وقد لا تكون فيها البطاقة أو المصغرة الكاملة التي يعرفها الفهرس.
        row = self.row(old_rel_path)

        def stored(column: str, fallback: Path | None) -> Path | None:
            value = row[column] if row is not None else None
            return (self.root / value) if value else fallback

        old_thumb = stored("thumb", entry.thumb_path)

        self._delete_previews(entry)
        shutil.move(str(entry.path), str(target))

        # المصغرة مشتقّة تُبنى من الأصل: فشل نقلها (مقفولة في برنامج آخر) لا
        # يجوز أن يُسقط نقل الصورة كلها. قبل هذا كان الاستثناء يخرج قبل كتابة
        # الصفّ، فيبقى الصفّ على المسار القديم والملف في الجديد — أي صورة لا
        # تظهر في المكتبة وملف في تصنيف بلا صفّ. الآن يُكتب الصفّ بلا مصغرة،
        # والعمل الخلفي يبنيها.
        new_thumb: Path | None = None
        if old_thumb is not None and old_thumb.exists():
            candidate = self.thumbnail_path_for(new_rel_path)
            candidate.parent.mkdir(parents=True, exist_ok=True)
            if candidate != old_thumb:
                try:
                    shutil.move(str(old_thumb), str(candidate))
                    new_thumb = candidate
                except OSError:
                    # البقايا القديمة تُزال إن أمكن، وإلا بقيت مشتقّاً يتيماً
                    # يعيد الفحص بناء بديله. ولا صفّ يشير إليها.
                    with contextlib.suppress(OSError):
                        old_thumb.unlink()
                    new_thumb = None
            else:
                new_thumb = candidate

        # البطاقة والمصغرة الكاملة اسمهما مشتق من اسم المصغرة، وهو مشتق من
        # المسار. تركهما في مكانهما كان يبقي في Thumbnails ملفات لا تخصّ صورة
        # (عشرات الكيلوبايت لكل صورة منقولة) ويترك الفهرس يشير إلى اسم لا علاقة
        # له بالمسار الجديد.
        try:
            new_card, new_fit, moves = self._carry_derived(
                old_rel_path,
                new_rel_path,
                row["card"] if row is not None else None,
                row["fit"] if row is not None else None,
            )
        except OSError:
            # نفس القاعدة للبطاقة والمعاينة: مشتقّات. الصفّ يُكتب بلاها،
            # ويُعاد بناؤها، ولا يُترك ملف بلا صفّ في تصنيف جديد.
            new_card, new_fit, moves = None, None, []

        try:
            self._write_moved_row(
                old_rel_path, new_rel_path, new_thumb, new_card, new_fit
            )
        except sqlite3.Error:
            # الفهرس لم يتغيّر: نعيد الملف إلى مكانه حتى لا يبقى مسار قديم فيه.
            if self._put_back(entry, target, old_thumb, new_thumb, moves):
                raise
            # التراجع فشل أيضاً: الملف الآن في المسار الجديد والفهرس ما زال
            # على القديم. بهذا الشكل لا تراه المكتبة، وفحصٌ تالٍ يضيفه صورةً
            # جديدة بلا اسمه ولا قصّه ولا دورانه. فتُكتب الحقيقة الواقعة على
            # القرص بدل أن يبقى الفهرس وحده على حال قديمة.
            try:
                self._write_moved_row(
                    old_rel_path, new_rel_path, new_thumb, new_card, new_fit
                )
            except sqlite3.Error as error:
                raise PhotoLeftAtNewPath(
                    f"الملف الآن في «{new_rel_path}» والفهرس ما زال على "
                    f"«{old_rel_path}»، فلا تظهر الصورة في المكتبة"
                ) from error

        entry.path = target
        entry.rel_path = new_rel_path
        entry.thumb_path = new_thumb
        entry.card_thumb = (self.root / new_card) if new_card else None
        entry.fit_view = (self.root / new_fit) if new_fit else None
        for group in self.duplicate_groups:
            if old_rel_path in group:
                group[group.index(old_rel_path)] = new_rel_path
        if dict.__contains__(self.entries, old_rel_path):
            dict.__delitem__(self.entries, old_rel_path)
        dict.__setitem__(self.entries, new_rel_path, entry)
        return entry

    def _carry_failure_records(self, old_rel_path: str, new_rel_path: str) -> None:
        """ينقل سجلَّي فشل المصغرة واللون من مسار إلى آخر، داخل معاملة القارئ.

        سجلّ الفشل ادّعاء عن المكان لا عن الملف: ``next_missing_thumbs``
        يستثني كل مسار له سجل، فسجلّ عالق على مسار يجعل أول صورة تسكنه لاحقاً
        محرومة من مصغرتها بلا سبب ظاهر. وكاتب واحد هنا لأن النقل وإعادة تسمية
        التصنيف كلاهما يغيّر المسار، ونسختان تفترقان في عمود.
        والصفّ في المسار الجديد يُحذف أولاً لأن المسار مفتاح أساسي، وسجلٌّ
        لمسار بلا صورة يصف شيئاً غير موجود.
        """
        for table in ("thumb_failures", "colour_failures"):
            self.conn.execute(f"DELETE FROM {table} WHERE rel_path = ?", (new_rel_path,))
            self.conn.execute(
                f"UPDATE {table} SET rel_path = ? WHERE rel_path = ?",
                (new_rel_path, old_rel_path),
            )

    def _forget_the_old_file(self, rel_path: str) -> None:
        """يمحو من صفّ المسار كل ما يخصّ الملف الذي كان فيه، قبل أن يسكنه غيره.

        الصفّ الغائب يُعاد استخدامه حين يصل ملف إلى مساره (المسار مفتاح)، فما
        يخصّ الملف القديم يبقى على الملف الجديد إن لم يُصفَّر: القص والتدوير
        يُطبَّقان على بكسل لم يُقصّ، وبطاقة القديمة تُعرض مكانه، وبصمة لونه
        تجعله نتيجةً في بحث عن لون ليس فيه، وسجلّ فشل المصغرة يحرمه مصغرته إلى
        الأبد. كلها ادّعاءات عن ملف لم يعد موجوداً (قيس 19:38).
        """
        self._drop_thumbs(rel_path, self.entries.get(rel_path))
        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        self.conn.execute(
            "UPDATE items SET crop = NULL, rotate = 0, angle = 0, colour = NULL,"
            " thumb_stamp = NULL, added_at = ?, updated_at = ? WHERE rel_path = ?",
            (now, now, rel_path),
        )
        for table in ("thumb_failures", "colour_failures"):
            self.conn.execute(f"DELETE FROM {table} WHERE rel_path = ?", (rel_path,))
        # وعضوية التكرار مفتاحها المسار: صورة جديدة في المسار ليست نسخة من
        # صورة قديمة، والمجموعة تُعاد إن كان لها سبب.
        self.conn.execute(
            "DELETE FROM duplicate_members WHERE rel_path = ?", (rel_path,)
        )
        kept = []
        for group in self.duplicate_groups:
            if rel_path in group:
                group.remove(rel_path)
            if group:
                kept.append(group)
        self.duplicate_groups = kept

    def _write_moved_row(
        self,
        old_rel_path: str,
        new_rel_path: str,
        new_thumb: Path | None,
        new_card: str | None,
        new_fit: str | None,
    ) -> None:
        """يكتب المسار الجديد في الفهرس، ومعَه ما نُقل من ملفات مشتقة.

        مكان واحد لهذين الاستعلامين: التراجع بعد فشلهما يكتب الشيء نفسه مرة
        ثانية، ولا يصحّ أن تختلف النسختان في عمود.
        """
        with self.conn:
            self.conn.execute(
                "UPDATE items SET rel_path = ?, folder = ?, thumb = ?,"
                " card = ?, fit = ?, updated_at = ? WHERE rel_path = ?",
                (
                    new_rel_path,
                    folder_of(new_rel_path),
                    self._thumb_rel(new_thumb),
                    new_card,
                    new_fit,
                    datetime.now().isoformat(sep=" ", timespec="seconds"),
                    old_rel_path,
                ),
            )
            self.conn.execute(
                "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                (new_rel_path, old_rel_path),
            )
            # وسجلّا الفشل مفتاحهما المسار أيضاً، ومكانهما دالة واحدة.
            self._carry_failure_records(old_rel_path, new_rel_path)

    def _put_back(
        self,
        entry: Entry,
        target: Path,
        old_thumb: Path | None,
        new_thumb: Path | None,
        moves: list[tuple[Path, Path]],
    ) -> bool:
        """يردّ ما نُقل إلى مكانه بعد فشل كتابة الفهرس.

        يعيد True إذا عاد ملف الصورة نفسه إلى مساره القديم. وما تعذّرت إعادته
        من الملفات المشتقة يبقى باسمه الجديد: المصغرة والبطاقة والمعاينة تُبنى
        من الأصل عند الحاجة، فلا يضيع شيء بفقدها. أما ملف الصورة فلا يُبنى من
        شيء، ولهذا هو وحده ما يُقاس عليه نجاح الردّ.
        """
        try:
            if target.exists():
                shutil.move(str(target), str(entry.path))
            if (
                new_thumb is not None
                and old_thumb is not None
                and new_thumb != old_thumb
                and new_thumb.exists()
            ):
                shutil.move(str(new_thumb), str(old_thumb))
            for source, destination in reversed(moves):
                if destination.exists():
                    shutil.move(str(destination), str(source))
        except OSError:
            # ردّ ملف مشتق فشل بعد فشل الفهرس: يُترك باسمه الجديد، لأنه يُبنى
            # من الأصل عند الحاجة. ما يُقاس هو ملف الصورة نفسه في السطر التالي،
            # وهو الوحيد الذي لا يُبنى من شيء.
            pass
        return entry.path.exists() and not target.exists()

    def rename(self, entry: Entry, name: str) -> None:
        self._refuse_when_read_only()
        clean_name = name.strip()
        if not clean_name:
            return
        # الفهرس أولاً ثم الذاكرة: لو فشلت الكتابة بقي الاسم في الشاشة كما هو
        # في الفهرس، بدل اسم جديد يختفي عند أول تحديث بلا كلمة.
        self._touch(entry.rel_path, name=clean_name)
        self.conn.commit()
        entry.name = clean_name
        self._stored(entry).name = clean_name

    def set_date(
        self,
        entry: Entry,
        date: datetime,
        time_known: bool = True,
        source: str = DATE_SOURCE_USER,
    ) -> None:
        """يضبط تاريخ صورة، ويكتب معه من أين جاء.

        الافتراضي ``user``: كل نداء من الواجهة هو تاريخ كتبه صاحب المكتبة
        بيده. ومن يقرأ التاريخ من مصدر - الاسم أو بيانات الصورة أو وقت
        الملف - يمرّر مصدره صريحاً، وإلا نُسب إلى يده ما لم يكتبه، وبقي
        تاريخه في «تاريخ مخمَّن» إلى الأبد.
        """
        self._refuse_when_read_only()
        # الفهرس أولاً ثم الذاكرة: قيس (06:08) بفهرس مشغول — `set_date` رفع
        # `OperationalError` بعد أن صار تاريخ الذاكرة 2020 والفهرس 2026، فبقيت
        # الشاشة تقول تاريخاً لم يُحفظ ويعود بعد إعادة التشغيل.
        self._touch(
            entry.rel_path,
            # الثانية دقة العمود في كل كاتب آخر، ووقت الملف يأتي بأجزاء من
            # الثانية: كتابته كما هي تُدخل في العمود شكلين لقيمة واحدة.
            date=date.isoformat(sep=" ", timespec="seconds"),
            time_known=1 if time_known else 0,
            date_source=source,
        )
        entry.date = date
        entry.time_known = time_known
        entry.date_source = source
        stored = self._stored(entry)
        stored.date = date
        stored.time_known = time_known
        stored.date_source = source
        self.conn.commit()
        # عدّ الخلاف المخزَّن صار قديماً: تاريخ تغيّر. تلميح يقول رقماً عن حال
        # لم تبقَ أسوأ من رقم بطيء.
        self._date_disagreements = None

    # -- التكرارات --------------------------------------------------------

    def duplicate_group_of(self, rel_path: str) -> list[str] | None:
        """مجموعة التكرار التي تنتمي إليها الصورة، أو None."""
        for group in self.duplicate_groups:
            if rel_path in group:
                return group
        return None

    def link_duplicates(self, rel_paths: list[str]) -> list[str]:
        """يربط عدة صور في مجموعة تكرار واحدة (دون حذف أي منها)."""
        self._refuse_when_read_only()
        wanted: list[str] = []
        for path in rel_paths:
            if path in wanted:
                continue
            if self.row(path) is not None:
                wanted.append(path)
        if len(wanted) < 2:
            raise UserFacingValueError("اختر صورتين على الأقل للربط")

        merged: list[str] = []
        remaining: list[list[str]] = []
        for group in self.duplicate_groups:
            if set(wanted).intersection(group):
                merged.extend(group)
            else:
                remaining.append(group)
        merged.extend(wanted)
        merged = list(dict.fromkeys(merged))
        remaining.append(merged)
        self.duplicate_groups = remaining
        self._save_groups()
        # الإعلان يختم حالة الملفات في لحظته، فمنها يُقاس تغيّرها بعده.
        self.stamp_paths(merged)
        return merged

    def stamp_paths(self, rel_paths: list[str]) -> int:
        """يختم حالة مسارات في جدول المجموعات (حجم وطابع) بلا قراءة محتوى."""
        self._refuse_when_read_only()
        stamped = 0
        for rel_path in rel_paths:
            entry = self.entries.get(rel_path)
            stamp = file_stamp(entry.path) if entry is not None else None
            if stamp is None:
                continue
            with contextlib.suppress(sqlite3.Error):
                self.conn.execute(
                    "UPDATE duplicate_members SET size = ?, mtime = ?"
                    " WHERE rel_path = ?",
                    (stamp[0], stamp[1] / 1_000_000_000, rel_path),
                )
                stamped += 1
        if stamped:
            self.conn.commit()
        return stamped

    def unlink_duplicate(self, rel_path: str) -> None:
        """يفصل الصورة عن مجموعة التكرار الخاصة بها."""
        self._refuse_when_read_only()
        for index, group in enumerate(self.duplicate_groups):
            if rel_path in group:
                group.remove(rel_path)
                if len(group) < 2:
                    self.duplicate_groups.pop(index)
                break
        self._save_groups()

    def duplicate_groups_live(self) -> list[list[Entry]]:
        """مجموعات التكرار التي ما زال عضوان منها على الأقل في المكتبة."""
        groups: list[list[Entry]] = []
        for group in self.duplicate_groups:
            entries = [
                entry
                for entry in (self.entries.get(rel_path) for rel_path in group)
                if entry is not None and entry.status == "ok"
            ]
            if len(entries) >= 2:
                groups.append(entries)
        return groups

    def keeper_for(self, group: list[str]) -> str:
        """الصورة التي تُحفظ من مجموعة التكرار: الأقدم تاريخاً، ثم أول مسار.

        الأقدم هو الأصل عادةً، والباقي نسخ عنه. القاعدة مكتوبة هنا حتى تُشرح
        للمستخدم في سطر واحد بدل أن يبدو الاختيار عشوائياً.
        """
        dated = [
            (row["date"], rel_path)
            for rel_path in group
            if (row := self.row(rel_path)) is not None
        ]
        if not dated:
            raise UserFacingValueError("لا صور في المجموعة")
        dated.sort()
        return dated[0][1]

    def duplicate_groups_live_paths(self) -> list[list[str]]:
        """مسارات الصور في المجموعات التي ما زال عضوان منها في المكتبة."""
        return [
            [entry.rel_path for entry in group] for group in self.duplicate_groups_live()
        ]

    def verify_duplicate_group(
        self, group: list[str], known: GroupVerdict | None = None
    ) -> GroupVerdict:
        """هل كل أعضاء المجموعة متطابقون فعلاً بالبصمة الكاملة؟

        البصمة الجزئية (الحجم وأول 128 كيلوبايت) تجمع الصور، والبصمة الكاملة
        وحدها تسمح بالحذف. صورة تعذّرت قراءتها مشكلة، لا تطابق.

        ``known`` حكم سابق على المجموعة نفسها: بصمته تُقبل للملف الذي لم تتغيّر
        حالته (الحجم وتاريخ التعديل) منذ قراءته كاملة، ويُعاد قراءة ما تغيّر
        فقط. وهذا لما يُعرض على الشاشة لا للحذف: ``dedupe_group`` لا يقبل
        حكماً سابقاً، ويقرأ كل عضو كاملاً في لحظة النقل.
        """
        digests: dict[str, str] = {}
        stamps: dict[str, tuple[int, int]] = {}
        unreadable: list[str] = []
        for rel_path in group:
            entry = self.entries.get(rel_path)
            if entry is None:
                unreadable.append(rel_path)
                continue
            stamp = file_stamp(entry.path)
            if (
                stamp is not None
                and known is not None
                and known.stamps.get(rel_path) == stamp
                and rel_path in known.digests
            ):
                digests[rel_path] = known.digests[rel_path]
                stamps[rel_path] = stamp
                continue
            digest = full_hash(entry.path)
            if digest is None or stamp is None:
                unreadable.append(rel_path)
                continue
            digests[rel_path] = digest
            stamps[rel_path] = stamp
        if unreadable:
            return GroupVerdict(ok=False, unreadable=unreadable)
        if len(set(digests.values())) != 1:
            first = digests[group[0]]
            return GroupVerdict(
                ok=False,
                differing=[path for path, digest in digests.items() if digest != first],
            )
        # قُرئت البايتات كلها، فحالة الملفات الآن معلومة يقيناً: تُختم، فيصير
        # عدّ الشريط بعدها مبنياً على تحقق لا على إعلان.
        self.stamp_paths(list(group))
        return GroupVerdict(ok=True, digests=digests, stamps=stamps)

    def dedupe_group(self, group: list[str], keep: str) -> int:
        """ينقل بقية أعضاء مجموعة التكرار إلى السلة، بعد تحقق كامل أولاً.

        لا ينقل شيئاً إذا لم تتطابق البصمات الكاملة: بصمة جزئية قد تجمع صورتين
        مختلفتين، والحذف على بصمة جزئية غير مسموح مهما قال الفهرس. النقل إلى
        السلة يجعل العملية قابلة للتراجع.

        والقراءة تقع الآن، لا في المراجعة السابقة: حكمُ «هما متطابقتان» يُبنى
        على بصمة كاملة تُقرأ من الملف الذي بين أيدينا لحظة الحذف. القبول بحكم
        سابق كان يمرّ على ملف تغيّر محتواه وبقي حجمه وطابعه (نسخٌ يحفظ
        الطابع، أو استرجاع من نسخة احتياطية)، فيُقال عن صورتين مختلفتين إنهما
        واحدة وتخرج إحداهما من المكتبة.
        """
        self._refuse_when_read_only()
        live = [path for path in group if self.row(path) is not None]
        if len(live) < 2:
            raise UserFacingValueError("المجموعة أقل من صورتين")
        if keep not in live:
            raise UserFacingValueError("الصورة المحفوظة ليست من المجموعة")
        verdict = self.verify_duplicate_group(live)
        if not verdict.ok:
            raise GroupRefused(verdict)
        moved = 0
        for rel_path in live:
            if rel_path == keep:
                continue
            entry = self.entries.get(rel_path)
            if entry is None:
                continue
            self.trash(entry)
            moved += 1
        # بقي عضو واحد في المكتبة، فلم تعد مجموعة. الفرعان هنا كانا يُزيلان
        # الفهرس نفسه، فأحدهما سطر ميت يوهم بأن بقاء عضو يعني بقاء مجموعة.
        for index, existing in enumerate(self.duplicate_groups):
            if keep in existing:
                self.duplicate_groups.pop(index)
                break
        self._save_groups()
        return moved

    def dedupe_excluded(self) -> list[str]:
        """المسارات التي يخفيها فلتر «إخفاء المكرر»: كل عضو ليس الأحدث في مجموعته.

        استعلام واحد للأعضاء كلهم، لا استعلام لكل عضو: يُنادَى عند كل إعادة
        بناء للشاشة حين يكون الفلتر مفتوحاً، وكان يكلّف استعلاماً لكل صورة في
        كل مجموعة في كل رسم - قراءة بطيئة لا خاطئة، فلا رسالة تُقال عنها.
        والتواريخ تُقرأ من الفهرس لا من جدول ``duplicate_members``، لأن ذلك
        الجدول نسخة مشتقّة قد تكون قديمة (حفظه لا يرفع، انظر ``_save_groups``)
        و``duplicate_groups`` في الذاكرة هو الأصل.
        """
        self._refuse_when_read_only()
        # ما زال كما أُعلنت فقط: مجموعة تغيّر عضو فيها أو فقدت ملفاً ليست
        # «مكررة»، وإخفاء صورة منها كان يخفيها بدعوى قديمة. والقياس رخيص
        # (وجود وحجم وطابع) ولا يقرأ بايتاً، وثمنه إحصاء عند كل إعادة رسم
        # والفلتر مفتوح، وهو ثمن إخفاء صورة بلا دليل.
        members = [
            rel_path
            for group in self.duplicate_groups_state().intact
            for rel_path in group
        ]
        if not members:
            return []
        dates: dict[str, str] = {}
        # دفعات: عدد معاملات الاستعلام الواحد محدود في SQLite، ومكتبة فيها
        # مجموعة كبيرة تمرّ الحد.
        for start in range(0, len(members), _IN_CHUNK):
            chunk = members[start : start + _IN_CHUNK]
            marks = ",".join("?" * len(chunk))
            dates.update(
                {
                    row["rel_path"]: row["date"]
                    for row in self.conn.execute(
                        "SELECT rel_path, date FROM items"
                        f" WHERE status = 'ok' AND rel_path IN ({marks})",
                        chunk,
                    )
                }
            )
        excluded: list[str] = []
        for group in self.duplicate_groups:
            dated = sorted(
                ((dates[rel_path], rel_path) for rel_path in group if rel_path in dates),
                reverse=True,
            )
            excluded.extend(rel_path for _, rel_path in dated[1:])
        return excluded

    def trash_entries(
        self,
        entries: list[Entry],
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> TrashReport:
        """ينقل مجموعة صور إلى السلة واحدة بعد الأخرى، ويقبل الإيقاف بينها.

        الإيقاف لا يفقد شيئاً: كل صورة نُقلت هي ملف كامل في السلة، والباقي لم
        يُمسّ. التقرير يعيد ما نُقل فعلاً، فالتراجع يستعيده وحده.
        """
        self._refuse_when_read_only()
        report = TrashReport(planned=len(entries))
        # الغائب يُفصل هنا أيضاً، لا في الشاشات وحدها: من ينادي ``trash_entries``
        # مباشرة (حذف تصنيف) كان يُحصي الغائب فاشلاً بلا اسم.
        present = [entry for entry in entries if file_is_there(entry)]
        report.gone = [entry for entry in entries if not file_is_there(entry)]

        def one(entry: Entry) -> None:
            self.trash(entry)
            report.trashed += 1
            report.done.append(entry)

        run = run_batch(
            present,
            one,
            should_stop=should_stop,
            progress=_with_names(progress, len(entries)),
        )
        _fill_report_failure(report, run)
        report.cancelled = run.cancelled
        return report

    def trash(self, entry: Entry) -> Path:
        """ينقل ملف الصورة إلى سلة البرنامج، وينقل معه مفتاح الصفّ.

        القاعدة التي تحكم هذا: المفقود يبقى مفتاحه لأن الملف متوقَّع هناك،
        والمحذوف ينتقل مفتاحه لأن الملف انتقل فعلاً. وكانت الحالتان تُعاملان
        معاملة واحدة، فبقي صفّ في السلة يحتلّ مساراً في Data لا يسكنه: صورة
        جديدة تصل إلى ذلك المسار لا تُضاف، ويُقال للمستخدم إن المسار محجوز
        لصورة في السلة. قيس ذلك قبل التغيير.
        """
        self._refuse_when_read_only()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        relative = Path(self.data_rel_path(entry.rel_path))
        target = self.trash_dir / stamp / relative
        counter = 2
        while target.exists():
            # خانتان في السلة تحملان الاسم نفسه: الثانية كانت تستبدل الأولى
            # بصمت، لأن shutil.move على ملف قائم يكتب فوقه بلا سؤال. والنسخة
            # الأولى في السلة قد تكون الصورة الوحيدة الباقية من صورة.
            target = self.trash_dir / stamp / relative.with_name(
                f"{relative.stem}_{counter}{relative.suffix}"
            )
            counter += 1
        target.parent.mkdir(parents=True, exist_ok=True)
        # النيّة قبل الفعل: انقطاع بعدها يُقرأ عند الإقلاع فيُنهى النقل بدل
        # أن يبقى ملف في السلة لا يعرف به أحد وصفّ في المكتبة بلا ملف.
        intent = self.conn.execute(
            "INSERT INTO trash_intents(ts, name, from_rel, to_path) VALUES(?, ?, ?, ?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                entry.name,
                entry.rel_path,
                str(target),
            ),
        )
        self.conn.commit()
        intent_id = intent.lastrowid
        shutil.move(str(entry.path), str(target))
        old_rel = entry.rel_path
        trash_rel = self._thumb_rel(target) or old_rel
        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        with self.conn:
            self.conn.execute(
                "UPDATE items SET rel_path = ?, folder = ?, status = 'trashed',"
                " trash_path = ?, updated_at = ? WHERE rel_path = ?",
                (trash_rel, folder_of(trash_rel), trash_rel, now, old_rel),
            )
            # سجلّا الفشل مفتاحهما المسار: يتبعان الصورة إلى السلة، وإلا
            # بقيا على مسار صار حرّاً وحُرِم ساكنه الجديد من مصغرته.
            self._carry_failure_records(old_rel, trash_rel)
            # وعضوية التكرار كذلك: الصورة ما زالت هي، ومفتاحها انتقل.
            # وفشل هذا الفهرس لا يُفشل النقل: هو مشتقّ من duplicate_groups في
            # الذاكرة، و``_save_groups`` يعيد كتابته. إسقاط النقل كله من أجله
            # كان يجعل جدولاً تالفاً يمنع الحذف إلى السلة.
            with contextlib.suppress(sqlite3.Error):
                self.conn.execute(
                    "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                    (trash_rel, old_rel),
                )
        self.conn.execute("DELETE FROM trash_intents WHERE id = ?", (intent_id,))
        self.conn.commit()
        for group in self.duplicate_groups:
            if old_rel in group:
                group[group.index(old_rel)] = trash_rel
        dict.pop(self.entries, old_rel, None)
        entry.rel_path = trash_rel
        entry.path = target
        entry.status = "trashed"
        dict.__setitem__(self.entries, trash_rel, entry)
        return target

    def data_rel_path(self, rel_path: str) -> str:
        """المسار الأصلي لصورة في السلة: ``Trash/<stamp>/<rel>`` ← ``<rel>``.

        مسار صفّ في السلة هو مساره هناك، فكل ما يخصّ ملفاتها المشتقة (المصغرة
        والمعاينة) يُحسب من المسار الأصلي: تلك الملفات بُنيت له قبل الحذف.
        وما ليس في السلة يُعاد كما هو.
        """
        parts = PurePosixPath(rel_path).parts
        if len(parts) >= 3 and parts[0] == self.trash_dir.name:
            return "/".join(parts[2:])
        return rel_path

    def trash_state(self) -> TrashState:
        """ما في السلة الآن، مقيساً على القرص لا على الصفوف وحدها.

        السلة تُقرأ من صفوف الفهرس، وملف أحدها قد يُحذف من خارج البرنامج
        (مجلد السلة يُنسخ أو يُنظَّف). الصفّ يبقى، والملف يذهب، فتقول الشاشة
        «في السلة» عن صورة لا تُستعاد: زرّ الاستعادة يعطي «ملف السلة غير
        موجود». ولا يُخزَّن هذا العدد في ذاكرة: الحذف من خارج البرنامج لا
        يُغيّر ``write_version``، فمخزونٌ مفتاحه النسخة يقول «سليمة» عن ملف
        ذهب. ثمنه إحصاء ملفات عند فتح السلة، وهو موضع لا يُنادى في حلقة رسم.
        """
        state = TrashState()
        for row in self.conn.execute(
            "SELECT rel_path, trash_path FROM items WHERE status = 'trashed'"
            " ORDER BY date DESC, rel_path ASC"
        ):
            state.rows += 1
            trash_path = row["trash_path"]
            if trash_path and (self.root / trash_path).exists():
                state.restorable += 1
            else:
                # الاسم الذي يعرفه المستخدم هو اسم الصورة، لا مسارها في السلة.
                state.lost.append(self.data_rel_path(row["rel_path"]))
        return state

    def trashed_entries(self) -> list[Entry]:
        rows = self.conn.execute(
            "SELECT * FROM items WHERE status = 'trashed' ORDER BY date DESC, rel_path ASC"
        )
        return [self.entry_from_row(row) for row in rows]

    def restore_from_trash(self, entry: Entry) -> Entry:
        """يعيد صورة من السلة إلى Data، ويحفظ اسمه وتاريخه وقصّه.

        وملفها قد يعود باسم آخر: إن كان في Data ملف بالاسم نفسه يُزاد عدّاد
        حتى يجد مكاناً (``name_2``، ``name_3``). و``name`` المعروض لا يتغيّر،
        فبطاقتان على الشاشة تحملان التسمية نفسها وإحداهما ملف آخر على القرص.
        فمن ينادي هذه الدالة يقول الاسم الجديد إن تغيّر: يقارن ``rel_path``
        قبل النداء وبعده، ويسمّي الملف في رسالته.
        """
        self._refuse_when_read_only()
        rel_path = entry.rel_path
        row = self.row(rel_path)
        if row is None or not row["trash_path"]:
            raise UserFacingValueError("لا يوجد ملف في السلة لهذه الصورة")
        source = self.root / row["trash_path"]
        if not source.exists():
            raise UserFacingValueError("ملف السلة غير موجود")
        # الاسم الأصلي يُقرأ من مسار السلة، لأن مفتاح الصفّ صار هو مسار السلة.
        target = self.data_dir / Path(self.data_rel_path(rel_path))
        counter = 2
        # الاسم مشغول في الفهرس كما هو مشغول على القرص: صفٌّ في المسار - ولو
        # كان ملفّه غائباً - يحجز المفتاح، وكتابة صفّ ثانٍ فيه ترفع
        # UNIQUE constraint failed بعد أن يكون الملف قد خرج من السلة، فيبقى
        # الصفّ يقول «في السلة» وملفه في Data بلا صفّ (قيس 19:44). والصفّ
        # الغائب لا يُنقل عن مساره: نقل ادّعائه يعني القول إن ملفه الضائع
        # متوقَّع في مكان لم يكن فيه، فلا يُتعرَّف عليه إن عاد إلى مساره.
        while (
            target.exists()
            or self.row(target.relative_to(self.data_dir).as_posix()) is not None
        ):
            target = target.with_name(f"{target.stem}_{counter}{target.suffix}")
            counter += 1
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        new_rel_path = target.relative_to(self.data_dir).as_posix()
        now = datetime.now().isoformat(sep=" ", timespec="seconds")
        with self.conn:
            self.conn.execute(
                "UPDATE items SET rel_path = ?, folder = ?, status = 'ok',"
                " trash_path = NULL, updated_at = ? WHERE rel_path = ?",
                (new_rel_path, folder_of(new_rel_path), now, rel_path),
            )
            # والعضوية القديمة في المسار الجديد تخصّ من كان فيه، لا العائدة.
            self.conn.execute(
                "DELETE FROM duplicate_members WHERE rel_path = ?", (new_rel_path,)
            )
            self.conn.execute(
                "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                (new_rel_path, rel_path),
            )
            if new_rel_path != rel_path:
                # عادت باسم آخر لأن الاسم صار مشغولاً: سجلّا الفشل مفتاحهما
                # المسار، فبقاؤهما على القديم يحرم الملف الجديد الذي أخذ ذلك
                # الاسم من مصغرته (``next_missing_thumbs`` يستثني كل مسار له
                # سجل). وهو العيب نفسه في الاتجاه المعاكس، قيس في اختبار
                # الاسترجاع: بقي السجلّ على a/p.jpg وعادت الصورة a/p_2.jpg.
                self._carry_failure_records(rel_path, new_rel_path)
        for group in self.duplicate_groups:
            if rel_path in group:
                group[group.index(rel_path)] = new_rel_path
        dict.pop(self.entries, rel_path, None)
        entry.rel_path = new_rel_path
        entry.path = target
        entry.status = "ok"
        dict.__setitem__(self.entries, new_rel_path, entry)
        return entry

    def purge(self, entry: Entry) -> None:
        """يحذف ملف الصورة نهائياً (عبر سلة النظام إن أمكن)، ثم يحذف سجلها."""
        self._refuse_when_read_only()
        row = self.row(entry.rel_path)
        target = None
        if row is not None and row["trash_path"]:
            target = self.root / row["trash_path"]
        elif entry.path.exists():
            target = entry.path
        if target is not None and target.exists():
            try:
                if _send2trash is None:
                    raise RuntimeError("send2trash غير متاحة")
                _send2trash(str(target))
            except Exception:  # pragma: no cover - يعتمد على النظام
                target.unlink(missing_ok=True)
        # كل ملف مشتق يُحذف معها: المصغرة وبطاقتها ونسخهما القديمة بأسماء
        # البصمة، والمعاينة الكاملة. حذف المصغرة والبطاقة وحدهما كان يترك
        # ملف المعاينة الكاملة في Thumbnails بعد كل حذف نهائي - ملف لا صفّ له
        # ولا صورة، ولا طريق للمستخدم إلى حذفه من البرنامج.
        # المصغرة والبطاقة والمعاينة بُنيت للمسار الأصلي قبل الحذف، ومفتاح
        # صفّ في السلة هو مساره في السلة: تُحسب من الأصل وإلا بقيت ملفات
        # يتيمة في Thumbnails بعد كل حذف نهائي.
        data_rel = self.data_rel_path(entry.rel_path)
        self._drop_thumbs(data_rel, entry)
        stale_previews = self._delete_previews(
            replace(entry, rel_path=data_rel) if data_rel != entry.rel_path else entry
        )
        # يُكتب السجل بعد أن صار الملف في غير مكانه: لا نُعلن حذفاً لم يقع
        self.log_destructive(entry)
        if stale_previews:
            # المعاينة ملف مشتقّ لا صورة: يُقال عدده ولا يُمنع به الحذف.
            self.notices.append(
                "تعذّر حذف "
                + arabic_count(
                    stale_previews,
                    one="معاينة واحدة",
                    two="معاينتان",
                    few="معاينات",
                    many="معاينة",
                )
                + " من مجلد Thumbnails، وقد تبقى بعد حذف الصورة. الصورة نفسها حُذفت."
            )
        for group in list(self.duplicate_groups):
            if entry.rel_path in group:
                group.remove(entry.rel_path)
                if len(group) < 2:
                    self.duplicate_groups.remove(group)
        dict.pop(self.entries, entry.rel_path, None)
        with self.conn:
            self.conn.execute("DELETE FROM items WHERE rel_path = ?", (entry.rel_path,))
            # سجلّا الفشل مفتاحهما المسار لا الصورة: النقل إلى السلة حملهما إلى
            # مسار السلة، فبقاؤهما بعد الحذف النهائي يتركان صفّاً على عنوان لا
            # ملف فيه ولا صفّ ولا طريق إلى إزالته من البرنامج. وأثره ظاهر:
            # ``thumb_failure_map`` يُقرأ في شريط التحذير، فيقول «تعذّر تجهيز
            # المصغرات: صورة واحدة» في مكتبة حُذفت صورتها، وتفصيله يشير إلى
            # ``Data/Trash/…`` وهو مسار لا وجود له (قيس 21:44). ويُنظَّف
            # المساران: مفتاح الصفّ (مسار السلة) ومسارها في Data لو كان الحذف
            # قبل النقل.
            for key in {entry.rel_path, data_rel}:
                self.conn.execute(
                    "DELETE FROM thumb_failures WHERE rel_path = ?", (key,)
                )
                self.conn.execute(
                    "DELETE FROM colour_failures WHERE rel_path = ?", (key,)
                )
        self._save_groups()

    # -- سجل الحذف النهائي ------------------------------------------------
    #
    # الحذف النهائي لا رجعة فيه، وتقريره في شريط يضيع إن أُغلق التطبيق في
    # منتصفه: يبقى المستخدم لا يعرف ما ذهب وما بقي. لذلك يُكتب كل حذف في
    # الفهرس أولاً، ويُعلَّم مقروءاً عند اكتمال العملية. فإن مات التطبيق بينهما
    # بقي الصف غير مقروء، فيُقال للمستخدم عند الإقلاع التالي ما ذهب.

    def log_destructive(self, entry: Entry, action: str = "purge") -> None:
        """يسجّل حذفاً نهائياً قبل أن يُعلَم مقروءاً.

        ويُسجَّل **مسار المكتبة** لا مكان الملف في السلة: كان العمود يحمل
        `Trash/<طابع>/…` للصورة التي مرّت بالسلة، ومسار المكتبة لغيرها، فيتغيّر
        معناه بالطريق الذي سلكته الصورة، ويقرأ صاحب المكتبة بعد أسبوع مساراً لم
        يكن في مكتبته قط (قيس 00:26). ومكان الملف حقيقة أخرى في عمود آخر،
        ومنه يُستأنف حذف انقطع.
        """
        self._refuse_when_read_only()
        row = self.row(entry.rel_path)
        trash_path = row["trash_path"] if row is not None else None
        library_path = self.data_rel_path(entry.rel_path) if trash_path else entry.rel_path
        self.conn.execute(
            "INSERT INTO destructive_log(ts, name, rel_path, action, trash_path, path_kind)"
            " VALUES(?, ?, ?, ?, ?, 'library')",
            (
                datetime.now().isoformat(timespec="seconds"),
                entry.name,
                library_path,
                action,
                trash_path,
            ),
        )
        self.conn.commit()

    def unseen_destructive(self) -> list[tuple[str, str, str | None, str | None]]:
        """ما حُذف نهائياً ولم يُعلَن بعد: الاسم، المسار، مكان الملف، معنى المسار.

        ومعنى المسار ``None`` يعني صفّاً كُتب قبل القرار 83: مساره قد يكون
        مكان الملف في السلة، فيُقال ذلك ولا يُدّعى أنه مسار مكتبة.
        """
        rows = self.conn.execute(
            "SELECT name, rel_path, trash_path, path_kind FROM destructive_log"
            " WHERE seen = 0 ORDER BY id"
        )
        return [
            (row["name"], row["rel_path"], row["trash_path"], row["path_kind"])
            for row in rows
        ]

    def mark_destructive_seen(self) -> None:
        """يُعلن ما في السجل مقروءاً: العملية اكتملت وقيلت للمستخدم."""
        self._refuse_when_read_only()
        self.conn.execute("UPDATE destructive_log SET seen = 1 WHERE seen = 0")
        self.conn.commit()

    def _finish_interrupted_trash(self) -> None:
        """ينهي نقلاً إلى السلة انقطع بين نقل الملف وتحديث صفّه، ويقول ما فعله.

        الحالة التي يُصلحها: الملف في السلة، والصفّ في المكتبة ما زال «ok» على
        مسار فارغ. لا يراها صاحبها في السلة (السلة تُقرأ من الصفوف)، ويرى في
        المكتبة صورة لا تُفتح. فإن كان الملف في مكان السلة فعلاً يُكتب الصفّ
        كما كان النقل سيكتبه، وإن كان في مكانه فالنقل لم يقع ويُترك الصفّ.
        """
        rows = self.conn.execute(
            "SELECT id, name, from_rel, to_path FROM trash_intents ORDER BY id"
        ).fetchall()
        if not rows:
            return
        finished: list[str] = []
        for row in rows:
            from_rel = row["from_rel"]
            to_path = Path(row["to_path"])
            stored = self.row(from_rel)
            source_gone = not (self.data_dir / self.data_rel_path(from_rel)).exists()
            # الصفّ تغيّر، أو الملف ما زال في مكانه، أو لا ملف في السلة: لا نقل
            # يُنهى، والنيّة تُسقط لأنها لم تعد تصف واقعاً.
            if (
                stored is None
                or stored["status"] != "ok"
                or not source_gone
                or not to_path.exists()
            ):
                self.conn.execute("DELETE FROM trash_intents WHERE id = ?", (row["id"],))
                continue
            trash_rel = self._thumb_rel(to_path) or from_rel
            now = datetime.now().isoformat(sep=" ", timespec="seconds")
            with self.conn:
                self.conn.execute(
                    "UPDATE items SET rel_path = ?, folder = ?, status = 'trashed',"
                    " trash_path = ?, updated_at = ? WHERE rel_path = ?",
                    (trash_rel, folder_of(trash_rel), trash_rel, now, from_rel),
                )
                self._carry_failure_records(from_rel, trash_rel)
                with contextlib.suppress(sqlite3.Error):
                    self.conn.execute(
                        "UPDATE duplicate_members SET rel_path = ? WHERE rel_path = ?",
                        (trash_rel, from_rel),
                    )
                self.conn.execute("DELETE FROM trash_intents WHERE id = ?", (row["id"],))
            dict.pop(self.entries, from_rel, None)
            finished.append(row["name"])
        if finished:
            first = finished[0]
            if len(finished) == 1:
                said = f"آخر مرة لم يكتمل النقل إلى السلة: أُكملت {photo_count(1)}، وهي «{first}»"
            else:
                said = (
                    f"آخر مرة لم يكتمل النقل إلى السلة: أُكمل نقل"
                    f" {photo_count(len(finished))}، أولها «{first}»"
                )
            self.notices.append(said + "، وهي الآن في السلة بملفها.")

    def _report_interrupted_purge(self) -> None:
        """يقول عند الإقلاع ما حُذف نهائياً في جلسة لم تكتمل، ويُنظّف نصفها.

        الانقطاع يقع بين حذف الملف وحذف الصفّ: ملف ذهب وصفّ بقي. والصفّ الباقي
        لا يُستعاد — السلة تعرض له زرّ استعادة يعطي «ملف السلة غير موجود» —
        فيُزال، ولا يُقال «ما بقي في السلة سليم» إلا إذا كان الباقي سليماً.
        والوجه الآخر: انقطاع قبل حذف الملف يترك الصورة في السلة تُستعاد، فيُقال
        ذلك بدل أن يُدّعى أنها حُذفت.
        """
        rows = self.unseen_destructive()
        if not rows:
            return
        cleared = 0
        still_there = 0
        legacy = 0
        for _name, rel_path, logged_trash, path_kind in rows:
            # الصفّ في الفهرس مفتاحه قد يكون مكان الملف في السلة؛ والسجلّ يعطي
            # المكان مباشرة بعد القرار 83، فيُقرأ منه، والمسار احتياطاً.
            row = self.row(logged_trash) if logged_trash else self.row(rel_path)
            if row is None:
                continue
            if path_kind is None:
                legacy += 1
            trash_path = row["trash_path"] or logged_trash
            if trash_path:
                file_left = (self.root / trash_path).exists()
            else:
                file_left = (self.data_dir / self.data_rel_path(rel_path)).exists()
            if file_left:
                still_there += 1
                continue
            # الحذف بمفتاح الصفّ نفسه لا بمسار السجلّ: بعد القرار 83 صار
            # مسار السجلّ مسار المكتبة، ومفتاح الصفّ في السلة مكان الملف.
            key = row["rel_path"]
            with self.conn:
                self.conn.execute("DELETE FROM items WHERE rel_path = ?", (key,))
            dict.pop(self.entries, key, None)
            cleared += 1
        first = rows[0][0]
        if len(rows) == 1:
            said = f"آخر مرة لم يكتمل الحذف النهائي: حُذفت {photo_count(1)}، وهي «{first}»"
        else:
            said = (
                f"آخر مرة لم يكتمل الحذف النهائي: حُذفت {photo_count(len(rows))}،"
                f" أولها «{first}»"
            )
        if cleared:
            said += "، وأُزيل صفّها من السلة فلا يبقى فيها ما يُستعاد بلا ملف"
        if still_there:
            said += "، والباقي لم يُحذف وما زال في السلة بملفه"
        if legacy:
            # صفوف كُتبت قبل القرار 83: المسار فيها قد يكون مكان الملف في
            # السلة لا مساره في المكتبة، فلا يُقدَّم على أنه مسار مكتبة.
            said += (
                f"، ومنها {photo_count(legacy)} سُجّلت قبل تصحيح السجلّ،"
                " فقد يكون مسارها مكان ملفها في السلة لا مساره في مكتبتك"
            )
        self.notices.append(said + ". والحذف النهائي لا رجعة فيه.")
        self.mark_destructive_seen()

    def empty_trash(
        self,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> TrashEmptyReport:
        """يفرّغ السلة صورة بعد صورة، ويقبل الإيقاف بينها.

        الإفراغ هو الفعل الوحيد الذي لا رجعة فيه، وكان يمشي على خيط الرسم:
        مئات الصور تعني نافذة متجمدة أثناء حذف لا يمكن التراجع عنه. الإيقاف
        آمن هنا لأن كل صورة تُحذف وحدها: ما بقي في السلة يبقى سليماً.
        """
        self._refuse_when_read_only()
        entries = self.trashed_entries()
        report = TrashEmptyReport(planned=len(entries))
        run = run_batch(
            entries,
            self.purge,
            should_stop=should_stop,
            progress=_with_names(progress, len(entries)),
        )
        report.deleted = run.done
        report.cancelled = run.cancelled
        _fill_report_failure(report, run)
        if not report.cancelled:
            # اكتمل الإفراغ وقيل للمستخدم: لا شيء ينتظر إعلاناً في الإقلاع
            self.mark_destructive_seen()
        return report

    # -- المصغرات ---------------------------------------------------------

    def _preview_files(self, entry: Entry) -> list[Path]:
        """كل نسخ المعاينة لهذه الصورة، أياً كان امتدادها.

        البحث بلا امتداد مقصود: النسخ القديمة كُتبت PNG، فلو بحثنا عن ``.jpg``
        فقط لبقيت ملفات PNG القديمة على القرص إلى الأبد.
        """
        key = hashlib.md5(entry.rel_path.encode("utf-8")).hexdigest()[:12]
        return [path for path in self.preview_dir.glob(f"{key}*") if path.is_file()]

    def _delete_previews(self, entry: Entry) -> int:
        """يحذف نسخ المعاينة، ولا يرفع: يعيد كم ملفاً تعذّر حذفه.

        المعاينة تُبنى من الأصل عند الطلب، فتعذّر حذفها ليس فشلاً في الصورة.
        ورفعُه كان يُسقط العمل كله من ستة مواضع: نقل تصنيف يُرفض لأن معاينة
        مقفولة، وإزالة تُترك نصفها، والأسوأ في ``purge`` - الملف قد حُذف
        فعلاً، والخطأ يُرفع قبل ``log_destructive``، فيضيع سجلّ ما ذهب ولا
        تُفرَّغ بقية السلة.
        """
        failed = 0
        for path in self._preview_files(entry):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # ملف مفتوح في نافذة عرض، أو قرص للقراءة فقط: يُترك كما هو
                # ويُقال عدده لمن يملك أن يقول للمستخدم.
                failed += 1
        return failed

    def preview_path(self, entry: Entry, max_side: int = PREVIEW_SIZE) -> Path:
        """نسخة معاينة مصحّحة الاتجاه، باسم يحمل بصمة محتواها.

        نفس سبب اسم البطاقة: الواجهة تخزّن الصورة حسب مصدرها، فاسم ثابت يعني
        صورة قديمة تبقى بعد إعادة القص.

        الصيغة JPEG لأن المعاينة صورة فوتوغرافية تُعرض على الشاشة: PNG صيغة
        صحيحة لمعاينة قد تحمل شفافية، وخاطئة لصورة كاميرا، فتكبّرها ثلاث مرات
        بلا فائدة مرئية. الحد 1600 لم يكن المشكلة قط.
        """
        self._refuse_when_read_only()
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        ready = self.cached_preview_path(entry)
        if ready is not None:
            return ready
        rotation = entry.rotate % 4
        tilt = entry.angle
        # بصمة محتوى الأصل بدل طابعه الزمني: كتابتان داخل نبضة ساعة واحدة
        # تحملان الطابع نفسه، فمقارنة "أحدث من" تعيد معاينة قديمة لصورة
        # تغيّرت. البصمة تقول ما إذا كان المحتوى نفسه، وهو السؤال.
        # البصمة نفسها تحمل ":" (حجم:تجزئة)، وهو محرف يمنع ويندوز، فتمر من
        # الدالة الواحدة التي تجعل كل اسم يكتبه التطبيق صالحاً على كل نظام.
        source = file_hash(entry.path) or "unknown"
        prefix = preview_key(entry.rel_path, rotation, tilt, source)
        for existing in self.preview_dir.glob(f"{prefix}-*.jpg"):
            if existing.stat().st_size > 0:
                return existing

        with open_photo(entry.path) as handle, Image.open(handle) as image:
            picture = adjusted_picture(image, rotation, tilt)
            picture.thumbnail((max_side, max_side))
            # JPEG لا يحمل شفافية: الشفافية تُسطَّح على أبيض كما في المصغرة.
            picture = self._flatten(picture)
            buffer = io.BytesIO()
            picture.save(buffer, "JPEG", quality=PREVIEW_QUALITY, optimize=True)
        data = buffer.getvalue()
        digest = hashlib.sha1(data).hexdigest()[:10]
        output = self.preview_dir / preview_file_name(prefix, digest)
        if not output.exists():
            output.write_bytes(data)
        for stale in self._preview_files(entry):
            if stale != output:
                stale.unlink(missing_ok=True)
        return output

    def cached_preview_path(self, entry: Entry) -> Path | None:
        """المعاينة إن كانت مبنية، بلا بناء ولا فتح للصورة نفسها.

        الشاشة تسأل أولاً: موجودة تُعرض فوراً، وغائبة تُبنى في الخلف بدل أن
        تتجمد النافذة 164ms لصورة 12 ميغابكسل و404ms لصورة 48.
        """
        if not self.preview_dir.is_dir():
            return None
        prefix = preview_key(
            entry.rel_path,
            entry.rotate % 4,
            entry.angle,
            file_hash(entry.path) or "unknown",
        )
        for existing in self.preview_dir.glob(f"{prefix}-*.jpg"):
            if existing.stat().st_size > 0:
                return existing
        return None

    def preview_stats(self) -> tuple[int, int]:
        """عدد ملفات المعاينة وحجمها بالبايت، لعرضهما قبل التنظيف."""
        if not self.preview_dir.is_dir():
            return (0, 0)
        files = [path for path in self.preview_dir.glob("*") if path.is_file()]
        sizes: list[int] = []

        def measure(path: Path) -> None:
            sizes.append(path.stat().st_size)

        # ملف اختفى بين السرد والقياس يُترك، والقياس يكمل: هذا عدٌّ لعرضه،
        # وإسقاطه كله من أجل معاينة واحدة يجعل الزر يقول «تعذّر» بلا سبب.
        run_batch(files, measure)
        return (len(sizes), sum(sizes))

    def clear_previews(self) -> PreviewReport:
        """يحذف كل المعاينات المؤقتة، ويقول ما حُذف وما تعذّر.

        المعاينة تُبنى عند الطلب من الأصل، فحذفها لا يفقد شيئاً: هو فقط
        الإجابة على "مجلد المكتبة صار أكبر من صوري". والعدد والبايتات تُقاس
        عمّا حُذف فعلاً لا عمّا كان مرشّحاً للحذف: معاينة مفتوحة في نافذة عرض
        لا تُحذف، وعدّها محذوفة يجعل الرسالة تكذب.
        """
        self._refuse_when_read_only()
        report = PreviewReport()
        files = (
            [path for path in self.preview_dir.glob("*") if path.is_file()]
            if self.preview_dir.is_dir()
            else []
        )

        def drop(path: Path) -> None:
            size = path.stat().st_size
            path.unlink(missing_ok=True)
            report.deleted += 1
            report.freed += size

        # العقد في ``run_batch``: معاينة واحدة مقفولة لا تُسقط التنظيف.
        run = run_batch(files, drop)
        report.failed = len(run.failures)
        if run.failures:
            report.failure = run.failures[0].reason
            report.failure_name = run.failures[0].item.name
        return report

    def thumbnail_path_for(self, rel_path: str) -> Path:
        """مسار المصغرة لصورة، لا يتشاركه ملفان أبداً.

        الاسم القديم كان يعتمد على المسار بعد استبدال الامتداد بـ .jpg، فكان
        photo.jpg و photo.png في المجلد نفسه يتشاركان ملفاً واحداً ويظهر كل
        منهما بقص الآخر. الآن يحمل اسم الملف بصمة قصيرة من مساره الكامل.
        """
        return self.thumbs_dir / Path(rel_path).parent / thumb_file_name(rel_path)

    def fit_thumbnail_path_for(self, rel_path: str) -> Path:
        """مسار المصغرة الكاملة لصورة، بنسبتها لا بمربع مقصوص."""
        return self.thumbs_dir / Path(rel_path).parent / fit_file_name(rel_path)

    def fit_thumbnail(self, entry: Entry) -> Path | None:
        """المصغرة الكاملة للعرض: النسخة الحديثة باسم بصمة، وإلا الأصلية.

        الاسم الثابت كان يُخزّن في Flet حسب مصدره، فيبقى القصّ القديم معروضاً؛
        والنسخة ذات البصمة تغيّر المصدر بالضرورة.
        """
        view = entry.fit_view
        if view is not None and view.exists():
            return view
        path = self.fit_thumbnail_path_for(entry.rel_path)
        return path if path.exists() else None

    def ensure_fit_thumbnail(self, entry: Entry) -> Path | None:
        """يضمن وجود المصغرة الكاملة، ويصنعها من الأصل إن غابت.

        المصغرة المربعة القائمة لا تكفي: قصّها إلى مربع هو ما نريد تجنّبه،
        فالصورة الكاملة تُقرأ من الأصل مرة واحدة ثم تُحفظ بنسبتها.
        """
        self._refuse_when_read_only()
        existing = self.fit_thumbnail(entry)
        if existing is not None:
            return existing
        if not entry.path.exists():
            return None
        for _attempt in range(3):
            # البصمة تُقرأ قبل البناء، كما في المصغرة: قراءتها بعد الكتابة كانت
            # تسجّل إعداداتٍ غيّرها المستخدم في أثناء البناء، فتُعرض صورة القصّ
            # القديم كأنها الجديدة، ولا شيء يعيد بناءها لأن الصفّ يقول إنها
            # حديثة. `_write_fit_view` يرفض ما لا يطابق بصمته.
            row = self.row(entry.rel_path)
            stamp = self._thumb_stamp(row) if row is not None else None
            with open_photo(entry.path) as handle, Image.open(handle) as image:
                with contextlib.suppress(Exception):  # pragma: no cover - حسب الصيغة
                    image.draft("RGB", (FIT_SIZE * 2, FIT_SIZE * 2))
                # الدوران والتسوية يُطبَّقان هنا كما في القص والتصدير. بناء المصغرة
                # من الصورة كما جاءت من الكاميرا كان يجعل تدوير صورة لا يُرى في
                # الشبكة ولا في التفاصيل، ويُرى في المصدَّر وحده.
                picture = adjusted_picture(image, entry.rotate, entry.angle)
                width, height = picture.size
                if entry.crop and len(entry.crop) == 4:
                    box = (entry.crop[0], entry.crop[1], entry.crop[2], entry.crop[3])
                else:
                    box = (0, 0, width, height)
                full = picture.crop(box)
                full.thumbnail((FIT_SIZE, FIT_SIZE))
                if full.mode in ("RGBA", "LA", "P"):
                    rgba = full.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    full = background
                else:
                    full = full.convert("RGB")
            row = self.row(entry.rel_path)
            current = self._thumb_stamp(row) if row is not None else None
            # الاسم يُحسب الآن لا قبل البناء: صورة نُقلت في أثناء البناء صار
            # لها اسم معاينة آخر، وكتابتها بالاسم القديم تترك الملف في مكان
            # وتضع الصفّ يشير إليه من مسار آخر.
            output = self.fit_thumbnail_path_for(entry.rel_path)
            if stamp is not None and current != stamp:
                # الإعدادات تغيّرت في أثناء البناء: إن كان صاحب التغيير قد كتب
                # نسخته فهي الصحيحة وتُعاد، وإلا يُعاد البناء بالجديدة.
                fresh = self.fit_thumbnail(entry)
                if fresh is not None:
                    return fresh
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            return self._write_fit_view(entry, full, output, stamp=stamp)
        # تغيّرت الإعدادات في كل محاولة: تُكتب البكسلات بدل ترك التفاصيل بلا
        # نسخة عرض أبداً - القديم خير من لا شيء. لكنها تُسجَّل ببصمة ما بُنيت
        # به لا ببصمة الصفّ: لو تُركت البصمة كما هي لقال الصفّ إن نسخة العرض
        # حالية، فلا يعيدها شيء أبداً، وهي بالضبط الصورة القديمة التي تُعرض
        # كأنها الجديدة.  # pragma: no cover
        output = self.fit_thumbnail_path_for(entry.rel_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        written = self._write_fit_view(entry, full, output, stamp=None)
        self._record_thumb_stamp(entry, stamp)
        return written

    def _write_fit_view(
        self,
        entry: Entry,
        picture: Image.Image,
        fit: Path,
        *,
        stamp: str | None = None,
    ) -> Path | None:
        """نسخة عرض من المصغرة الكاملة، باسم يحمل بصمة محتواها.

        Flet يخزّن الصورة حسب مصدرها: باسم ثابت كان القصّ الجديد لا يظهر حتى
        بعد إعادة التشغيل، لأن الملف نفسه لم يُبنَ ثانية. البصمة في الاسم
        تجعل المصدر مختلفاً بالضرورة، والملف السابق يُحذف.
        """
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=FIT_QUALITY, optimize=True)
        data = buffer.getvalue()
        digest = hashlib.sha1(data).hexdigest()[:10]
        # الحارس نفسه الذي على البطاقة: نسخة العرض مشتقة من مصغرةٍ ما، ويجب
        # أن تكون تلك المصغرة هي الحالية لحظة الكتابة، وإلا كُتبت نسخة من قصٍّ
        # قديم ووُضع مسارها في الصفّ.
        if stamp is not None:
            row = self.row(entry.rel_path)
            current = self._thumb_stamp(row) if row is not None else None
            if current != stamp:
                return None
        target = fit.with_name(f"{fit.stem}-{digest}{fit.suffix}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(data)
        previous = entry.fit_view
        self._touch(entry.rel_path, fit=self._thumb_rel(target))
        entry.fit_view = target
        self._stored(entry).fit_view = target
        self.conn.commit()
        if previous is not None and previous != target and previous.exists():
            previous.unlink(missing_ok=True)
        return target

    def _drop_fit(self, entry: Entry) -> None:
        """يُسقط المصغرة الكاملة ونسخة عرضها: القصّ تغيّر فليُبنَ الاثنان."""
        fit = self.fit_thumbnail_path_for(entry.rel_path)
        candidates = [fit]
        if fit.parent.exists():
            candidates.extend(fit.parent.glob(f"{fit.stem}-*{fit.suffix}"))
        for path in candidates:
            path.unlink(missing_ok=True)
        self._touch(entry.rel_path, fit=None)
        entry.fit_view = None
        self._stored(entry).fit_view = None

    def colour_source_path(self, rel_path: str) -> Path:
        """الملف الذي تُقرأ منه بصمة اللون: المصغرة إن وُجدت، وإلا الأصل.

        المصغرة هي ما يراه المستخدم في البطاقة، وهي مربع مقصوص من مركز
        الصورة: فالبصمة تصف ما يُعرض لا ما في الملف. وهي أيضاً أرخص بكثير -
        600 بكسل بدل 48 ميغابكسل، 0.83 مللي مقابل 6.03.
        """
        thumb = self.thumbnail_path_for(rel_path)
        if thumb.exists():
            return thumb
        return self.data_dir / rel_path

    def _write_card(
        self,
        entry: Entry,
        thumb: Path,
        picture: Image.Image | None = None,
        *,
        stamp: str | None = None,
    ) -> Path | None:
        """يشتق مصغرة البطاقة، باسم يحمل بصمة محتواها.

        الاسم الثابت كان يجعل مسار الصورة في الواجهة لا يتغيّر بعد القص، وFlet
        يخزّن الصورة حسب مصدرها، فبقي القص الجديد غير ظاهر حتى إعادة التشغيل.
        البصمة في الاسم تجعل المصدر الجديد مختلفاً بالضرورة.

        ``picture`` هي المصغرة نفسها في الذاكرة، وتُمرَّر دائماً من المسارين
        الذين يكتبان المصغرة. قراءة الملف بعد كتابته كانت تعطي على ويندوز
        محتوى المصغرة السابقة، فتُشتق بطاقة قديمة من مصغرة جديدة.
        """
        if card_path_of(thumb) is None:
            return None
        if picture is None:
            with Image.open(thumb) as image:
                picture = image.convert("RGB")
        card_picture = picture.convert("RGB").copy()
        card_picture.thumbnail((CARD_SIZE, CARD_SIZE))
        buffer = io.BytesIO()
        card_picture.save(buffer, "JPEG", quality=82, optimize=True)
        data = buffer.getvalue()
        digest = hashlib.sha1(data).hexdigest()[:10]
        # الحارس: البطاقة مشتقة من مصغرةٍ ما، ويجب أن تكون تلك المصغرة هي
        # الحالية لحظة الكتابة. العامل الخلفي يبني بطاقة من مصغرة قديمة بينما
        # يقصّ المستخدم صورته، فتصل الكتابة المتأخرة وتضع بطاقة القص القديم في
        # الصفّ - صورة خاطئة تُعرض كأنها صحيحة، ولا شيء فيها يبدو غريباً.
        # القارئ الوحيد لهذا الحارس هو من يعرف البصمة التي بنى بها.
        if stamp is not None:
            row = self.row(entry.rel_path)
            current = self._thumb_stamp(row) if row is not None else None
            if current != stamp:
                # لا ملف يُكتب ولا صفّ يُلمس: الرفض قبل أي أثر.
                return None
        card = thumb.with_name(card_file_name(thumb.name, digest))
        card.parent.mkdir(parents=True, exist_ok=True)
        if not card.exists():
            card.write_bytes(data)
        previous = entry.card_thumb
        self._touch(entry.rel_path, card=self._thumb_rel(card))
        entry.card_thumb = card
        self._stored(entry).card_thumb = card
        self.conn.commit()
        if previous is not None and previous != card and previous.exists():
            previous.unlink(missing_ok=True)
        return card

    def _drop_card(self, entry: Entry) -> None:
        """يسقط البطاقة وحدها: المصغرة تغيّرت، فالبطاقة القديمة لم تعد تصفها.

        بعد رفض كتابة بطاقة (تغيّرت المصغرة بين القراءة والكتابة) كانت الإشارة
        إلى البطاقة القديمة تبقى، و`ensure_thumbnail` لا يبني إلا عند غيابها،
        فتُعرض بطاقة قصٍّ سابق بجانب مصغرة جديدة بلا نهاية.
        """
        previous = entry.card_thumb
        self.conn.execute(
            "UPDATE items SET card = NULL WHERE rel_path = ?", (entry.rel_path,)
        )
        entry.card_thumb = None
        self._stored(entry).card_thumb = None
        self.conn.commit()
        if previous is not None and previous.exists():
            previous.unlink(missing_ok=True)

    def _drop_thumbs(self, rel_path: str, entry: Entry | None = None) -> None:
        """يسقط مصغرة الصورة وبطاقتها بعد أن تغيّر محتوى الأصل.

        مصغرة مشتقة من صورة أخرى أسوأ من غيابها: تُعرض مكان الصورة الجديدة
        وتبقى حتى يُعاد القص. إسقاطها يجعل العامل يبنيها من الملف الجديد.
        """
        thumb = self.thumbnail_path_for(rel_path)
        candidates = [
            thumb,
            thumb.with_name(f"{thumb.stem}.card{thumb.suffix}"),
            *thumb.parent.glob(f"{thumb.stem}.card-*{thumb.suffix}"),
        ]
        fit = self.fit_thumbnail_path_for(rel_path)
        candidates.extend([fit, *fit.parent.glob(f"{fit.stem}-*{fit.suffix}")])
        for path in candidates:
            path.unlink(missing_ok=True)
        self.conn.execute(
            "UPDATE items SET thumb = NULL, card = NULL, fit = NULL WHERE rel_path = ?",
            (rel_path,),
        )
        if entry is not None:
            entry.thumb_path = None
            entry.fit_view = None
            entry.card_thumb = None

    def ensure_thumbnail(self, entry: Entry) -> Path | None:
        """يضمن وجود مصغرة للصورة ومصغرة بطاقة مشتقة منها.

        إن لم تكن للصورة مصغرة بعد، تُصنع تلقائياً من منتصفها (أو من منطقة
        القص المحفوظة إن وُجدت)، فلا تظهر بطاقة بالأصل الكامل ولا يحتاج
        المستخدم إلى قص كل صورة عند الإضافة.

        القاعدة في هذه الدالة، وهي التي أخطأت فيها مرتين في يوم واحد: **الصفّ
        هو المرجع، لا حقل الكائن**. الكائن ``Entry`` نسخة في الذاكرة قد تتأخر
        عن الصفّ (إعادة إدخال صورة عاد ملفها تكتب عمود ``thumb`` فارغاً وتبقي
        الكائن يشير إلى الملف). الوثوق بالكائن هنا كذب مرتين: مرة في الحفظ
        (``make_thumbnail`` كتب الملف ثم لم يتحقق من كتابة الصفّ)، ومرة في
        التبنّي (هذا الفرع أرجع ملفاً موجوداً بلا أن يكتب المؤشر، فبقي الصفّ
        بلا مصغرة أبداً و``next_missing_thumbs`` يعيده في كل دفعة). فكل قرار
        هنا يُقرأ من ``self.row(...)``، والملف الذي لا يشير إليه الصفّ لا
        يُتبنّى بل يُبنى من جديد.
        """
        self._refuse_when_read_only()
        thumb = entry.thumb_path
        # الصفّ هو المرجع لا حقل الكائن. صورة عاد ملفها إلى Data كان ملف
        # مصغرتها قد بقي على القرص، بينما الصفّ يقول إنها بلا مصغرة (إعادة
        # الإدخال تكتب عمود thumb فارغاً). الوثوق بالكائن كان يُرجع الملف بلا
        # أن يكتب المؤشر، فيبقى الصفّ بلا مصغرة إلى الأبد ويعود الطابور يعرض
        # الصورة نفسها في كل دفعة: قيس في مسبار 14:03 - صُنعت 2 وبقي thumb
        # فارغاً، فحلقة «حتى لا تبقى صورة ناقصة» لا تنتهي.
        pointer_row = self.row(entry.rel_path) if thumb is not None else None
        points_here = pointer_row is not None and bool(pointer_row["thumb"])
        if thumb is not None and thumb.exists() and points_here:
            if entry.card_thumb is None or not entry.card_thumb.exists():
                try:
                    # البصمة الحالية تُمرَّر مع الطلب: لو تغيّرت المصغرة بين
                    # القراءة والكتابة رُفضت البطاقة بدل أن تُكتب قديمة.
                    row = self.row(entry.rel_path)
                    stamp = self._thumb_stamp(row) if row is not None else None
                    self._write_card(entry, thumb, stamp=stamp)
                except OSError:
                    # المصغرة موجودة والبطاقة مشتقة منها: فشل كتابتها لا يمنع
                    # عرض المصغرة، وتُبنى في المرة التالية.
                    return thumb
            return thumb
        if not entry.path.exists():
            return None

        written = False
        for _attempt in range(3):
            # الصفّ قد يكون اختفى في أثناء الطابور: نُقلت الصورة أو ذهبت إلى
            # السلة. لا يُكتب ملف لمسار لا صفّ له، ولا تُسجَّل بصمة عليه.
            row = self.row(entry.rel_path)
            if row is None:
                return None
            # البصمة تُقرأ قبل البناء: هي وصف الإعدادات التي ستُبنى بها هذه
            # البكسلات. قراءتها بعد الكتابة كانت تسجّل إعداداتٍ غيّرها المستخدم
            # في أثناء البناء، فتُعرض مصغرة قصٍّ قديم كأنها الحالية، ولا شيء
            # يعيد بناءها لأن الصفّ يقول إنها حديثة.
            stamp = self._thumb_stamp(row)
            with open_photo(entry.path) as handle, Image.open(handle) as image:
                # draft يجعل libjpeg يفكّ ترميز JPEG بمقاس أصغر مباشرةً (1/2 أو 1/4)
                # بدل فك 12 ميجابكسل كاملة لصنع مصغرة 600 بكسل. لا أثر له على غير JPEG.
                with contextlib.suppress(Exception):  # pragma: no cover - حسب الصيغة
                    image.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))
                # الدوران والتسوية يُطبَّقان هنا كما في القص والتصدير. بناء المصغرة
                # من الصورة كما جاءت من الكاميرا كان يجعل تدوير صورة لا يُرى في
                # الشبكة ولا في التفاصيل، ويُرى في المصدَّر وحده.
                picture = adjusted_picture(image, entry.rotate, entry.angle)
                width, height = picture.size
                if entry.crop and len(entry.crop) == 4:
                    box = (entry.crop[0], entry.crop[1], entry.crop[2], entry.crop[3])
                    full_box = box
                else:
                    side = min(width, height)
                    left = (width - side) // 2
                    top = (height - side) // 2
                    box = (left, top, left + side, top + side)
                    # المصغرة مربّعة، والمعاينة ليست: كتابتها من صندوق المربّع
                    # كانت تقصّ الصورة العريضة إلى مربّع في شاشة التفاصيل —
                    # فمن يفتح صورة أفقية يرى طرفيها مقطوعين، ويُقاس ذلك في
                    # مقاس المعاينة (250×250 لصورة 400×250).
                    full_box = (0, 0, width, height)
                cropped = picture.crop(box)
                cropped.thumbnail((THUMB_SIZE, THUMB_SIZE))
                if cropped.mode in ("RGBA", "LA", "P"):
                    cropped = cropped.convert("RGBA")
                    background = Image.new("RGB", cropped.size, (255, 255, 255))
                    background.paste(cropped, mask=cropped.getchannel("A"))
                    cropped = background
                else:
                    cropped = cropped.convert("RGB")

                buffer = io.BytesIO()
                cropped.save(buffer, "JPEG", quality=88, optimize=True)
                data = buffer.getvalue()
                # من الفك نفسه: المصغرة الكاملة بنسبة الصورة، بلا قراءة ثانية
                full = picture.crop(full_box)
                full.thumbnail((FIT_SIZE, FIT_SIZE))
                if full.mode in ("RGBA", "LA", "P"):
                    rgba = full.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    full = background
                else:
                    full = full.convert("RGB")

            row = self.row(entry.rel_path)
            current = self._thumb_stamp(row) if row is not None else None
            # الاسم يُحسب الآن لا قبل البناء: صورة نُقلت إلى تصنيف آخر في
            # أثناء البناء صار لها اسم مصغرة آخر، وكتابتها بالاسم القديم كانت
            # تترك الملف في مكان وتضع الصفّ يشير إليه من مسار آخر - ملف يهبط
            # حيث لا ينتظره أحد.
            output = self.thumbnail_path_for(entry.rel_path)
            if stamp is not None and current != stamp:
                # الإعدادات تغيّرت في أثناء البناء: ما في اليد لا يصف الصفّ
                # الآن. إن كان صاحب التغيير قد كتب مصغرته فهي الصحيحة وتُعاد
                # كما هي؛ وإلا يُعاد البناء بالإعدادات الجديدة، ولا تُكتب صورة
                # قديمة فوق صحيحة.
                # والملف الذي لا يشير إليه الصفّ ليس مصغرة هذه الصورة: تبنّيه
                # كان يترك الصفّ بلا مؤشر إلى الأبد، والصورة تعود في كل دفعة.
                if output.exists() and row is not None and row["thumb"]:
                    return output
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)
            thumb_stamp = self._record_thumb_stamp(entry, stamp)
            written = True
            break
        if not written:  # pragma: no cover - تغيّرت الإعدادات في كل محاولة
            # لا تُترك الصورة بلا مصغرة أبداً: تُكتب البكسلات ببصمتها هي،
            # فيبقى الصفّ صادقاً ولو أنها لم تطابق الإعدادات الحالية.
            output = self.thumbnail_path_for(entry.rel_path)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)
            thumb_stamp = self._record_thumb_stamp(entry, stamp)
        # المصغرة الكاملة تُكتب من مكان واحد، باسم يحمل بصمة محتواها.
        # كتابتها باسم ثابت هنا كانت تُبقي Flet يعرض النسخة القديمة بعد
        # الدوران أو التسوية - وهو العطل نفسه الذي أُصلح للبطاقة.
        self._drop_fit(entry)
        # المصغرة الكاملة زيادة للعرض بنسبة الصورة: لو تعذّرت كتابتها
        # فالتفاصيل تعرض المربّعة، ولا يجوز أن يُفشل ذلك بناء المصغرة.
        with contextlib.suppress(OSError):
            self._write_fit_view(
                entry,
                full,
                self.fit_thumbnail_path_for(entry.rel_path),
                stamp=thumb_stamp,
            )

        entry.thumb_path = output
        self._stored(entry).thumb_path = output
        card = self._write_card(entry, output, cropped, stamp=thumb_stamp)
        if card is None:
            # المصغرة تغيّرت في أثناء البناء: لا تبقى إشارة إلى بطاقة قديمة.
            self._drop_card(entry)
        self._touch(entry.rel_path, thumb=self._thumb_rel(output))
        # replace=True: هذه المصغرة كُتبت الآن لهذا الصفّ، وأي بصمة قائمة تصف
        # بكسلات المصغرة السابقة. بدونها كان تدوير صورة أو تسويتها يترك
        # البصمة القديمة، فتُصنَّف في مجموعة لون الصورة قبل التدوير، ولا
        # تظهر حيث يبحث عنها.
        self._fill_colour_from(entry.rel_path, output, replace=True)
        # نجحت المصغرة: لا سبب لبقاء الصورة في قائمة الفشل
        self.conn.execute(
            "DELETE FROM thumb_failures WHERE rel_path = ?", (entry.rel_path,)
        )
        self.conn.commit()
        return output

    def _rebuild_after_change(self, entry: Entry, *, fit: bool = False) -> None:
        """يعيد بناء ما هو مشتقّ بعد تغيير محفوظ، وفشله لا يُلغي التغيير.

        القصّ والتدوير والتسوية تُكتب في الفهرس وتُثبَّت قبل هذه الخطوة. فشل
        المصغرة بعدها لا يعني أن العملية لم تقع، وقول «تعذّر» عنها يجعل
        المستخدم يعيدها أو يظنّ ما حفظه ضاع. وتُسجَّل في قائمة فشل المصغرات،
        فيجدها زرّ الإعادة ويقول سببها بدل أن تختفي.
        """
        try:
            if fit:
                self.ensure_fit_thumbnail(entry)
            else:
                self.ensure_thumbnail(entry)
        except Exception as error:  # noqa: BLE001 - يُسجَّل ويُقال، لا يُبتلع
            with contextlib.suppress(Exception):
                self.record_thumb_failure(entry.rel_path, failure_record(error))

    def set_angle(self, entry: Entry, angle: float) -> Entry:
        """يسوّي الصورة بزاوية صغيرة، ويعيد بناء مصغرتها.

        القص المحفوظ يخص زاوية أخرى، فيُلغى. الأصل لا يُكتب أبداً: التسوية تُطبَّق
        على المصغرة والبطاقة فقط، فالصورة التي في Data تبقى كما جاءت من الكاميرا.
        """
        self._refuse_when_read_only()
        tilt = float(angle)
        # الفهرس أولاً كما في `rotate_entry`: تسوية تفشل كانت تترك الزاوية في
        # الذاكرة، فتُكتب في مصغرة لاحقة بلا أن يقول البرنامج إنها حُفظت.
        self._touch(
            entry.rel_path,
            angle=tilt,
            thumb=None,
            card=None,
            crop=None,
        )
        entry.angle = tilt
        self._stored(entry).angle = tilt
        for stale in (entry.thumb_path, entry.card_thumb):
            if stale is not None:
                stale.unlink(missing_ok=True)
        entry.thumb_path = None
        entry.card_thumb = None
        entry.crop = None
        self.conn.commit()
        self._delete_previews(entry)
        self._rebuild_after_change(entry)
        return entry

    def export_entries(
        self,
        entries: list[Entry],
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> ExportReport:
        """يصدّر مجموعة صور واحدة بعد الأخرى، ويقبل الإيقاف بين صورة وأخرى.

        التصدير في الواجهة كان يمشي على خيط الرسم: ألف صورة تعني نافذة
        متجمدة بلا تقدّم ولا إيقاف. هنا يُنادى من خيط، وما كُتب يبقى مكتوباً.
        """
        report = ExportReport(planned=len(entries))

        def one(entry: Entry) -> None:
            lost: list[str] = []
            target = self.export_entry(entry, lost=lost)
            expected = export_file_name(entry.path.stem, target.suffix)
            if target.name != expected:
                report.renamed.append(target.name)
            report.written += 1
            if lost:
                report.exif_lost += 1
                if not report.exif_note:
                    report.exif_note = lost[0]

        run = run_batch(
            entries,
            one,
            should_stop=should_stop,
            progress=_with_names(progress, len(entries)),
        )
        report.cancelled = run.cancelled
        _fill_report_failure(report, run)
        return report

    def export_entry(
        self,
        entry: Entry,
        folder: Path | None = None,
        quality: int = 95,
        lost: list[str] | None = None,
    ) -> Path:
        """يكتب نسخة معدّلة من الصورة بدقتها الأصلية، والأصل لا يُمسّ.

        التعديلات محفوظة كإعدادات، فالتصدير هو الموضع الوحيد الذي تُطبَّق فيه
        على الملف. الاسم الافتراضي بجوار الأصل مع لاحقة ``-edited``، وملف
        موجود لا يُستبدل أبداً: يُضاف رقم بدل ذلك.

        ``lost`` يستقبل سبب نقص بيانات EXIF إن نقصت: الملف يُكتب في كل حال،
        ومن يصدّر يجب أن يعرف أن بياناته لم تُنقل قبل أن يبني على الملف.
        """
        if folder is None:
            # بلا مجلد يكتب التصدير بجوار الصورة، أي داخل المكتبة - ومكتبة
            # «للعرض فقط» لا تُكتب. قيس (02:09) في الجرد: «تصدير» في شاشة
            # التفاصيل كتب `p1-edited.jpg` في مجلد المكتبة ولم يقل شيئاً.
            # ومع مجلد مختار يُكتب خارج المكتبة، ويبقى مباحاً.
            self._refuse_when_read_only()
        source = Path(entry.path)
        if not source.exists():
            # بلا errno كان السبب يمر بنصه الخام: مسار إنجليزي داخل جملة
            # عربية وبلا مخرج. ENOENT يجعل describe_io_error يقول
            # «اختفى الملف» و failure_text يقول ما يعمله المستخدم.
            raise FileNotFoundError(
                errno.ENOENT, "الصورة غير موجودة", str(source)
            )
        target = self._export_target(entry, folder)
        with open_photo(source) as handle, Image.open(handle) as image:
            picture = adjusted_picture(image, entry.rotate, entry.angle)
            if entry.crop:
                left, top, right, bottom = entry.crop
                width, height = picture.size
                pixels = (
                    max(0, min(width, round(left))),
                    max(0, min(height, round(top))),
                    max(0, min(width, round(right))),
                    max(0, min(height, round(bottom))),
                )
                if pixels[2] - pixels[0] < 1 or pixels[3] - pixels[1] < 1:
                    raise UserFacingValueError("منطقة القص المحفوظة غير صالحة")
                picture = picture.crop(pixels)

            fmt = EXPORT_FORMATS.get(target.suffix.lower(), "JPEG")
            if fmt == "JPEG" and picture.mode not in ("RGB", "L"):
                picture = self._flatten(picture)

            options: dict[str, object] = {}
            if fmt in ("JPEG", "WEBP"):
                options.update(quality=quality, optimize=True)
            elif fmt == "PNG":
                options.update(optimize=True)
            # الاتجاه صار مطبّقاً على البكسلات، فالوسم يجب أن يقول ذلك، وإلا
            # عرض أي برنامج آخر الصورة مائلة مرة أخرى.
            exif, exif_note = self._export_exif(image)
            if exif:
                options["exif"] = exif
            elif exif_note and lost is not None:
                lost.append(exif_note)
            # الكتابة إلى اسم مؤقت ثم نقل ذرّي إلى الاسم النهائي: الكتابة
            # المباشرة كانت تترك ملفاً نصف مكتوب بالاسم المتوقع حين يفشل
            # القرص أو القراءة، فيبدو التصدير ناجحاً وملفه تالف، ويكتب
            # التصدير التالي بجواره _2 لأن الاسم صار مشغولاً.
            # الاسم المؤقت يحمل اسم البرنامج: ملف نصف مكتوب بعد انقطاع لا بد
            # من أن يُعرف لمن هو حتى يُزال، والاسم العادي لا يقول ذلك.
            partial = target.with_name(f"{EXPORT_PARTIAL_PREFIX}{target.name}.part")
            self._sweep_partials(target.parent)
            try:
                try:
                    picture.save(partial, fmt, **options)
                except (TypeError, ValueError):
                    # صيغة لا تقبل البيانات: تُكتب الصورة، ويُقال إن البيانات
                    # لم تُنقل، بدل أن يكتشفها المستخدم ناقصة في برنامج آخر.
                    if "exif" in options:
                        options.pop("exif")
                        if lost is not None:
                            lost.append(
                                f"صيغة التصدير {isolate_ltr(fmt)} لا تحمل بيانات EXIF"
                            )
                    picture.save(partial, fmt, **options)
                os.replace(partial, target)
            except BaseException:
                # لا يبقى نصف ملف في مجلد المستخدم
                with contextlib.suppress(OSError):
                    partial.unlink(missing_ok=True)
                raise
        return target

    def _sweep_partials(self, directory: Path) -> None:
        """يزيل بقايا تصدير انقطع في هذا المجلد.

        ملف ``.ImageLibriry-*.part`` في مجلد المستخدم لا صورة ولا صفّ: بقي من
        تصدير مات في منتصفه، ولا شيء آخر يعرف عنه. يُزال هنا لأن الاسم يقول
        لمن هو — ولا يُمسّ إلا باسم البرنامج نفسه، ولا ملف كُتب في الدقيقة
        الأخيرة (قد يكون تصديراً جارياً الآن).
        """
        # ساعة الحائط لا الساعة الرتيبة: عمر الملف يُقاس بـmtime، وهو وقت حائط.
        fresh = time.time() - EXPORT_PARTIAL_GRACE
        for leftover in directory.glob(f"{EXPORT_PARTIAL_PREFIX}*.part"):
            try:
                if leftover.stat().st_mtime > fresh:
                    continue
            except OSError:
                continue
            with contextlib.suppress(OSError):
                leftover.unlink(missing_ok=True)

    @staticmethod
    def _flatten(picture: Image.Image) -> Image.Image:
        """يحوّل صورة ذات شفافية إلى RGB على خلفية بيضاء."""
        if picture.mode in ("RGBA", "LA", "P"):
            picture = picture.convert("RGBA")
            background = Image.new("RGB", picture.size, (255, 255, 255))
            background.paste(picture, mask=picture.getchannel("A"))
            return background
        return picture.convert("RGB")

    @staticmethod
    def _export_exif(image: Image.Image) -> tuple[bytes | None, str]:
        """بيانات EXIF كما هي، مع تصحيح وسم الاتجاه إلى "طبيعي".

        يعيد (البيانات، "") حين تُقرأ أو حين لا بيانات أصلاً، و(None، السبب)
        حين يتعذّر قراءتها: الفرق بين "لا بيانات" و"بيانات لم تُقرأ" هو الفرق
        بين صمت صحيح وطمأنة كاذبة.
        """
        try:
            exif = image.getexif()
            if not exif:
                return None, ""
            exif[0x0112] = 1
            return exif.tobytes(), ""
        except Exception:
            return None, "بيانات EXIF في الصورة غير مقروءة، فصُدّرت بلا بياناتها"


    def _export_target(self, entry: Entry, folder: Path | None) -> Path:
        """مسار التصدير، ولا يكون أبداً مسار الصورة الأصلية."""
        source = Path(entry.path)
        suffix = source.suffix.lower()
        if suffix not in EXPORT_FORMATS:
            suffix = ".jpg"
        if folder is None:
            # مجلد البرنامج: يُنشأ إن لم يكن، فهو ملكه.
            directory = self.edited_dir
            directory.mkdir(parents=True, exist_ok=True)
        else:
            # مجلد اختاره المستخدم: لا يُخترع. كان `mkdir(parents=True)`
            # يُعيد إنشاء مجلد حُذف بين كتابة مساره والكتابة فيه، فيُقال
            # «تم التصدير» عن مجلد لا يعرف صاحبه أنه عاد. والأسوأ: مسار فيه
            # خطأ إملائي كان يُنشئ شجرة مجلدات كاملة بلا سؤال.
            directory = Path(folder)
            if not directory.is_dir():
                raise FileNotFoundError(
                    errno.ENOENT, "المجلد غير موجود", str(directory)
                )
        original = source.resolve()
        candidate = directory / export_file_name(source.stem, suffix)
        counter = 2
        while candidate.resolve() == original or candidate.exists():
            candidate = directory / export_file_name(source.stem, suffix, counter)
            counter += 1
        return candidate

    def rotate_entry(self, entry: Entry, steps: int = 1) -> Entry:
        """يدوّر الصورة ربع دورة، ويعيد بناء مصغرتها في الاتجاه الجديد.

        القص المحفوظ يخص الاتجاه القديم، فيُلغى ويبدأ من جديد بمنتصف الصورة،
        حتى لا يُقص من صورة مدوّرة وفق إحداثيات صورة أخرى.
        """
        self._refuse_when_read_only()
        rotation = (entry.rotate + steps) % 4
        # الفهرس أولاً، والذاكرة بعده. قيس (05:44): كتابة تفشل (فهرس مشغول)
        # كانت تترك `entry.rotate` على الاتجاه الجديد، فيقول البرنامج «تعذر
        # تدوير الصورة» ثم يكتب المستخدم مصغرة فيخرج الاتجاه الذي قيل إنه فشل:
        # المصغرة (300, 400) عمودية والصورة على الشاشة أفقية. الكتابة التي
        # تفشل يجب ألا تترك أثراً في الذاكرة، وإلا صار للصورة اتجاهان.
        self._touch(
            entry.rel_path,
            rotate=rotation,
            thumb=None,
            card=None,
            crop=None,
        )
        entry.rotate = rotation
        self._stored(entry).rotate = rotation
        if entry.thumb_path is not None:
            entry.thumb_path.unlink(missing_ok=True)
        if entry.card_thumb is not None:
            entry.card_thumb.unlink(missing_ok=True)
        entry.thumb_path = None
        entry.card_thumb = None
        entry.crop = None
        self.conn.commit()
        self._delete_previews(entry)
        self._rebuild_after_change(entry)
        return entry

    def rotate_entries(
        self,
        entries: list[Entry],
        steps: int = 1,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> RotateReport:
        """يدوّر مجموعة صور واحدة بعد الأخرى، ويقبل الإيقاف بينها.

        التدوير يُحفظ في الفهرس لا في الملف: صورة لم تُدوّر بعد الإيقاف تبقى
        كما كانت، وصورة دُوّرت تبقى مدوّرة، فلا يضيع عمل ولا يُنصَف تعديل.
        والتقرير يعيد ما دُوّر فعلاً، لا ما كان مخططاً.
        """
        self._refuse_when_read_only()
        report = RotateReport(planned=len(entries))

        def one(entry: Entry) -> None:
            self.rotate_entry(entry, steps)
            report.rotated += 1
            report.done.append(entry)

        run = run_batch(
            entries,
            one,
            should_stop=should_stop,
            progress=_with_names(progress, len(entries)),
        )
        report.cancelled = run.cancelled
        _fill_report_failure(report, run)
        return report

    def next_missing_thumbs(
        self, limit: int = 50, *, include_vanished: bool = False
    ) -> list[str]:
        """أولويات العمل الخلفي: صور بلا مصغرة ولم يفشل صنعها سابقاً.

        السجل نفسه هو مؤشر التقدّم: الصورة تخرج من هذه القائمة بمجرد أن تصير
        لها مصغرة، فإعادة التشغيل تكمل من حيث توقفت بلا مؤشر منفصل يفسد.

        و``include_vanished`` يضم ما يقول الفهرس إن لها مصغرة وقد حُذف ملفها
        من الكاش. لا يُفعل افتراضياً: مسح الشجرة لكل دفعة عمل خلفي ثمن بلا
        مقابل في الحالة السليمة، ويُطلب صراحةً من زر «أعد صناعة المصغرات».
        """
        rows = self.conn.execute(
            "SELECT i.rel_path FROM items i"
            " LEFT JOIN thumb_failures f ON f.rel_path = i.rel_path"
            " WHERE i.status = 'ok' AND i.thumb IS NULL AND f.rel_path IS NULL"
            " ORDER BY i.date DESC LIMIT ?",
            (int(limit),),
        )
        paths = [row["rel_path"] for row in rows]
        if not include_vanished:
            return paths
        existing = self._existing_thumbnails()
        for row in self.conn.execute(
            "SELECT i.rel_path FROM items i"
            " LEFT JOIN thumb_failures f ON f.rel_path = i.rel_path"
            " WHERE i.status = 'ok' AND i.thumb IS NOT NULL AND f.rel_path IS NULL"
            " ORDER BY i.date DESC"
        ):
            rel_path = row["rel_path"]
            name = (Path(rel_path).parent / thumb_file_name(rel_path)).as_posix()
            if name in existing or rel_path in paths:
                continue
            paths.append(rel_path)
            if len(paths) >= int(limit):
                break
        return paths

    def record_thumb_failure(self, rel_path: str, error: str) -> None:
        """يتذكر صورة تعذّر صنع مصغرة لها حتى لا تتكرر المحاولة في كل دفعة."""
        self._refuse_when_read_only()
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO thumb_failures(rel_path, error, at)"
                " VALUES(?, ?, ?)",
                (
                    rel_path,
                    shorten_reason(error),
                    datetime.now().isoformat(sep=" ", timespec="seconds"),
                ),
            )

    def thumb_failure_map(self) -> dict[str, str]:
        """كل صورة في المكتبة تعذّرت مصغرتها مع سبب الفشل كما سجّله العامل.

        القارئ يحتاج السبب لا العدد فقط: بطاقة تقول "تعذّرت" بلا سبب تترك
        المستخدم بلا خطوة تالية.

        والصفّ الذي ذهب ملفه لا يُعدّ: سجلّه يبقى في الجدول (فإن عاد الملف
        عاد السبب صحيحاً)، لكن الشريط يعدّ الصور التي في المكتبة. بلا هذا
        الشرط ظهرت الصورة الواحدة في تحذيرين متناقضين: «ملفاتها مفقودة من
        Data: صورة واحدة»، و«تعذّر تجهيز المصغرات: صورة واحدة، أول سبب: الملف
        ليس صورة يمكن قراءتها» — وسببٌ عن ملف ليس في القرص (قيس 23:48).
        """
        return {
            row["rel_path"]: row["error"]
            for row in self.conn.execute(
                "SELECT f.rel_path AS rel_path, f.error AS error FROM thumb_failures f"
                " JOIN items i ON i.rel_path = f.rel_path AND i.status = 'ok'"
            )
        }

    def paths_with_guessed_date(self) -> list[str]:
        """الصور التي تاريخها مخمَّن: من وقت تعديل الملف، أو بلا مصدر معروف.

        الشرط من ``GUESSED_DATE_SOURCES`` نفسها التي تقرأها لوحة التفاصيل،
        فلا يفترق عدّ الشريحة وحكم الصورة الواحدة.
        """
        named = [source for source in GUESSED_DATE_SOURCES if source is not None]
        marks = ",".join("?" * len(named))
        sql = (
            "SELECT rel_path FROM items WHERE status = 'ok'"
            f" AND (date_source IS NULL OR date_source IN ({marks}))"
            " ORDER BY date DESC, rel_path ASC"
        )
        return [row["rel_path"] for row in self.conn.execute(sql, tuple(named))]

    def count_date_disagreements(self) -> tuple[int, int]:
        """كم صورة يخالف تاريخُ اسمها تاريخَ صورتها، من كم صورة لها الاثنان.

        السؤال الذي يقرر أسبقية الاسم على EXIF: إن كان الخلاف نادراً فالأسبقية
        لا تؤذي، وإن كان شائعاً فهي تكتب تاريخاً خاطئاً على صور كثيرة.

        والمقام ليس كل المكتبة: صورة بلا تاريخ في اسمها أو بلا بيانات في
        صورتها لا يمكن أن تخالف، فعدّها في المقام يجعل النسبة تبدو أصغر مما
        هي. ويُقاس على مستوى اليوم لا الثانية: الاسم قد يحمل ساعة، وبيانات
        الصورة قد تحمل أخرى، والخلاف المقصود هو خلاف اليوم.

        ويفتح كل صورة لها تاريخ في اسمها، فهو ليس للنداء في كل رسم: يُخزَّن
        نتيجةً في الذاكرة (``_date_disagreements``) لمن يناديه من تلميح أو زرّ.
        """
        if self._date_disagreements is not None:
            return self._date_disagreements
        considered = 0
        disagreeing = 0
        for row in self.conn.execute(
            "SELECT rel_path, date FROM items"
            " WHERE status = 'ok' AND date_source = 'name'"
        ):
            taken = exif_taken_at(self.data_dir / row["rel_path"])
            if taken is None:
                continue
            considered += 1
            if str(taken.date()) != row["date"][:10]:
                disagreeing += 1
        self._date_disagreements = (disagreeing, considered)
        return self._date_disagreements

    def paths_without_thumbnail(self, *, verify_disk: bool = False) -> list[str]:
        """الصور بلا مصغرة على القرص، من المخزن ما لم تتغيّر المكتبة.

        والمقايضة مكتوبة لا متروكة لتُكتشف: المخزن مفتاحه ``write_version``،
        فحذف ملف مصغرة من خارج التطبيق لا يحرّكه. فبين آخر ``verify_disk=True``
        ولحظة الحذف يمكن أن يقول الرقم شيئاً قديماً. والتفعيل - فتح الشريحة -
        هو حيث تُستعاد حقيقة القرص، والرسم يقرأ آخر رقم معروف فلا ينتظر.
        """
        cached = self._missing_thumbs
        if not verify_disk and cached is not None and cached[0] == self.write_version:
            return list(cached[1])
        version = self.write_version
        paths = self._find_missing_thumbs()
        self._missing_thumbs = (version, paths)
        return list(paths)

    def _find_missing_thumbs(self) -> list[str]:
        """الصور التي لا مصغرة لها على القرص، ومنها ما سُجّل فشله.

        الشرط الصادق هو الملف على القرص لا عمود ``thumb``: العمود قد يقول
        مصغرة وقد حُذفت من الكاش. وصفّ في ``thumb_failures`` يعني صورة تعذّرت
        مصغرتها، وهي بالضبط ما يُبحث عنه، فيُضمّ ولو بقي لها ملف قديم - وإلا
        صار الفلتر يخفي عين ما وُجد ليكشفه.
        """
        failed = set(self.thumb_failure_map())
        paths: list[str] = []
        for row in self.conn.execute(
            "SELECT rel_path, thumb FROM items WHERE status = 'ok'"
            " ORDER BY date DESC, rel_path ASC"
        ):
            rel_path = row["rel_path"]
            if rel_path in failed:
                paths.append(rel_path)
                continue
            thumb = row["thumb"]
            if thumb is None:
                # الفهرس يقول لا مصغرة: لا سؤال للقرص أصلاً
                paths.append(rel_path)
                continue
            # الفهرس يقول لها مصغرة: يُسأل عن ملفها وحده، لا عن الشجرة كلها
            if not (self.root / thumb).is_file():
                paths.append(rel_path)
        return paths

    def _existing_thumbnails(self) -> set[str]:
        """كل ملفات المصغرات الموجودة فعلاً، بمسح شجرة واحدة.

        السؤال عن كل صف على حدة (``exists``) يعني مئة ألف سؤال عن ملف على
        مكتبة كبيرة، ويُعاد مع كل رسم للشاشة. مسح الشجرة مرة واحدة أرخص
        بكثير: قراءة مجلد واحد لكل مجلد لا استدعاء نظام لكل صورة.
        """
        found: set[str] = set()
        if not self.thumbs_dir.exists():
            return found
        stack = [self.thumbs_dir]
        while stack:
            folder = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            found.add(
                                Path(entry.path).relative_to(self.thumbs_dir).as_posix()
                            )
            except OSError:  # pragma: no cover - مجلد اختفى أثناء المسح
                # مجلد المصغرات تغيّر تحتنا: يُتخطّى هذا العنصر وحده، والقائمة
                # تُبنى مما بقي.
                continue
        return found

    def record_colour_failure(self, rel_path: str, error: str) -> None:
        """يتذكر صورة تعذّرت قراءة بصمتها اللونية، بالسبب.

        صورة تُسقَط من الحساب بلا أثر تصبح صورة لا تظهر في «قريبة لوناً»
        ولا يقول شيء لماذا. والسبب يُحفظ كما وقع ليكون للمستخدم خطوة تالية.
        """
        self._refuse_when_read_only()
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO colour_failures(rel_path, error, at)"
                " VALUES(?, ?, ?)",
                (
                    rel_path,
                    shorten_reason(error),
                    datetime.now().isoformat(sep=" ", timespec="seconds"),
                ),
            )

    def clear_colour_failure(self, rel_path: str) -> None:
        """يمحو سبب فشل قديم بعد نجاح البصمة: سبب باقٍ على صورة سليمة كذب."""
        self._refuse_when_read_only()
        self.conn.execute(
            "DELETE FROM colour_failures WHERE rel_path = ?", (rel_path,)
        )

    def colour_failure_map(self) -> dict[str, str]:
        """كل صورة في المكتبة تعذّرت بصمتها مع سببها، ليُقال السبب لا العدد وحده.

        والصفّ الذي ذهب ملفه لا يُعدّ، كسجلّ المصغرات: سببٌ عن ملف ليس في
        القرص سببٌ لا يخصّ شيئاً، وسجلّه يبقى في الجدول حتى يعود الملف.
        """
        return {
            row["rel_path"]: row["error"]
            for row in self.conn.execute(
                "SELECT f.rel_path AS rel_path, f.error AS error FROM colour_failures f"
                " JOIN items i ON i.rel_path = f.rel_path AND i.status = 'ok'"
            )
        }

    def count_colour_failures(self) -> int:
        """عدد الصور التي تعذّرت بصمتها، وهو ما يعرضه سطر التحذير."""
        return int(
            self.conn.execute(
                "SELECT COUNT(*) FROM colour_failures f"
                " JOIN items i ON i.rel_path = f.rel_path AND i.status = 'ok'"
            ).fetchone()[0]
        )

    def clear_thumb_failures(self) -> int:
        self._refuse_when_read_only()
        row = self.conn.execute("SELECT COUNT(*) AS total FROM thumb_failures").fetchone()
        with self.conn:
            self.conn.execute("DELETE FROM thumb_failures")
        return int(row["total"]) if row else 0

    # المصغرات الناقصة: العدّ من الفهرس، وخصم ما فشل صنعه ببحث بالمفتاح في
    # جدول صغير. صيغة NOT IN كانت تُسقط الفهرس وتكلّف ثلاثين مللي ثانية.
    # أكبر نتيجة بحث تُحفظ مساراتها: بحث يطابق كل الصور لا يستحق الاحتفاظ
    # بمئة ألف مسار في الذاكرة.
    SEARCH_CACHE_LIMIT = 20000

    # ثابت: صف في thumb_failures يعني صورة بلا مصغرة، لأن نجاح المصغرة يحذف
    # صفّها (ensure_thumbnail). لذلك الطرح يعطي العدد بدقة بمسحين على الفهارس.
    # «قيد التجهيز» = صور بلا مصغرة وليس لها سجلّ فشل، لكل صورة بمسارها.
    # وكان الطرح كلياً: عدد الصور بلا مصغرة ناقص عدد سجلّات الفشل كلها. فسجلّ
    # فشل لصورة حُذفت نهائياً يُنقص عدّ صورة أخرى ما زالت تنتظر، ويزيد السجلّان
    # العدّ إلى ما تحت الصفر: قيس على مكتبة فيها ثلاث صور، فشلت مصغرتان
    # وحُذفتا، فصار «بقي -1 صورة» في تحذير الشريط.
    _PENDING_SQL = (
        "(SELECT COUNT(*) FROM items i WHERE i.status = 'ok' AND i.thumb IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM thumb_failures f"
        " WHERE f.rel_path = i.rel_path))"
    )

    def summary_counts(self) -> dict[str, int]:
        """عدّادات الشاشة الأولى في استعلام واحد: الكل، المفقود، وقيد التجهيز.

        ثلاثة استعلامات منفصلة كانت تكلف عشرات المللي ثانية على مئة ألف صورة
        في كل رسم للشاشة، وهي عدّادات تُقرأ معاً دائماً.
        """
        row = self.conn.execute(
            "SELECT"
            " (SELECT COUNT(*) FROM items WHERE status = 'ok') AS ok,"
            " (SELECT COUNT(*) FROM items WHERE status = 'missing') AS missing,"
            f" {self._PENDING_SQL} AS pending"
        ).fetchone()
        return {
            "ok": int(row["ok"] or 0),
            "missing": int(row["missing"] or 0),
            "pending": int(row["pending"] or 0),
        }

    def fill_missing_thumbs(
        self, limit: int = 200, *, include_vanished: bool = False
    ) -> int:
        """يصنع مصغرات لدفعة من الصور التي لا مصغرة لها، ويعيد عدد ما صُنع."""
        self._refuse_when_read_only()
        rows = [
            {"rel_path": rel_path}
            for rel_path in self.next_missing_thumbs(
                limit, include_vanished=include_vanished
            )
        ]
        made = 0

        def one(row: dict[str, str]) -> None:
            nonlocal made
            entry = self.entries.get(row["rel_path"])
            if entry is None:
                entry_row = self.row(row["rel_path"])
                if entry_row is None:
                    return
                entry = self.entry_from_row(entry_row)
            if self.ensure_thumbnail(entry) is not None:
                made += 1
            elif self.row(entry.rel_path) is None:
                # اختفت في أثناء الدفعة: ليست فشلاً، ولا سجل لها.
                return
            else:
                raise ThumbNotMade("لم تُصنع المصغرة")

        run = run_batch(rows, one)
        for failure in run.failures:
            rel_path = failure.item["rel_path"]  # type: ignore[index]
            if self.row(rel_path) is None:
                continue
            self.record_thumb_failure(rel_path, failure.reason)
        return made

    def make_thumbnail(
        self,
        entry: Entry,
        box: tuple[float, float, float, float],
        max_side: int = 600,
        rotate: int | None = None,
        angle: float | None = None,
    ) -> Path:
        """يقص الصورة وفق نسب (0..1) ويحفظ المصغرة، ويعيد مسارها."""
        self._refuse_when_read_only()
        left, top, right, bottom = box
        left, right = sorted((max(0.0, min(1.0, left)), max(0.0, min(1.0, right))))
        top, bottom = sorted((max(0.0, min(1.0, top)), max(0.0, min(1.0, bottom))))

        rotation = entry.rotate if rotate is None else rotate % 4
        tilt = entry.angle if angle is None else float(angle)
        with open_photo(entry.path) as handle, Image.open(handle) as image:
            picture = adjusted_picture(image, rotation, tilt)
            width, height = picture.size
            pixels = (
                round(left * width),
                round(top * height),
                round(right * width),
                round(bottom * height),
            )
            if pixels[2] - pixels[0] < 4 or pixels[3] - pixels[1] < 4:
                raise UserFacingValueError("المنطقة المحددة صغيرة جداً")

            cropped = picture.crop(pixels)
            cropped.thumbnail((max_side, max_side))

            # تحويل الصورة إلى RGB للسماح بحفظها بصيغة JPEG
            if cropped.mode in ("RGBA", "LA", "P"):
                cropped = cropped.convert("RGBA")
                background = Image.new("RGB", cropped.size, (255, 255, 255))
                background.paste(cropped, mask=cropped.getchannel("A"))
                cropped = background
            else:
                cropped = cropped.convert("RGB")

            output = self.thumbnail_path_for(entry.rel_path)
            output.parent.mkdir(parents=True, exist_ok=True)
            cropped.save(output, "JPEG", quality=88, optimize=True)

        old_thumb = entry.thumb_path
        old_crop, old_rotate, old_angle = entry.crop, entry.rotate, entry.angle
        stored = self._stored(entry)
        old_stored = (stored.crop, stored.rotate, stored.angle, stored.thumb_path)
        entry.thumb_path = output
        entry.crop = list(pixels)
        entry.rotate = rotation
        entry.angle = tilt
        stored.thumb_path = output
        stored.crop = list(pixels)
        stored.rotate = rotation
        stored.angle = tilt
        for attempt in (1, 2):
            try:
                self._touch(
                    entry.rel_path,
                    thumb=self._thumb_rel(output),
                    crop=json.dumps(list(pixels)),
                    rotate=rotation,
                    angle=tilt,
                )
            except Exception:
                if attempt == 1:
                    # المحاولة الثانية للقفل العابر: الكتابة تفشل مرة ثم تنجح،
                    # وإعادة المحاولة تحوّل النافذة إلى عطل كتابة حقيقي بدل
                    # عارض واحد يترك ملفاً جديداً بجوار صفّ قديم.
                    continue
                # فشلت الثانية: لا يُترك ملف القصّ الجديد بجوار صفّ يحمل القصّ
                # القديم. إعادة التوليد تثق بالصفّ لا بالملف (‏`ensure_thumbnail`
                # و`rebuild_thumbnail` يطبّقان `entry.crop` من الصفّ)، فتباعد
                # الملف عن الصفّ يردّ القصّ بصمت بعد أسبوع بلا سبب ظاهر. الحذف
                # يجعل الاثنين يتفقان فوراً: المصغرة مشتقّة، وتُبنى من الصفّ
                # بالقصّ القديم، والمستخدم يرى الخطأ في اللحظة.
                with contextlib.suppress(Exception):
                    output.unlink(missing_ok=True)
                entry.thumb_path = old_thumb
                entry.crop, entry.rotate, entry.angle = old_crop, old_rotate, old_angle
                stored.crop, stored.rotate, stored.angle, stored.thumb_path = old_stored
                with contextlib.suppress(Exception):
                    self.conn.rollback()
                raise
            else:
                break
        # البصمة تُسجَّل بعد أن صار الصفّ يصف ما في الملف: القصّ الجديد. تسجيلها
        # قبل تحديث الصفّ كان يجعل كل قصّ يبدو مصغرةً بإعدادات قديمة، فيُعرض
        # «مصغرتها بُنيت بإعدادات غير حالية» عن صورة قُصّت للتوّ.
        thumb_stamp = self._record_thumb_stamp(entry)
        card = self._write_card(entry, output, cropped, stamp=thumb_stamp)
        if card is None:
            # رُفضت البطاقة لأن المصغرة تغيّرت في الأثناء: تُسقط القديمة كي
            # يبنيها العامل من المصغرة الجديدة، بدل أن تبقى بطاقة قصٍّ سابق.
            self._drop_card(entry)
        # القصّ غيّر المصغرة، والبصمة تصف المصغرة: تتبعها.
        self._fill_colour_from(entry.rel_path, output, replace=True)
        self.conn.commit()
        # وما يُعرض في القائمة هو المصغرة الكاملة، فتُبنى من القصّ الجديد -
        # وفشلها لا يُلغي قصّاً حُفظ: الصفّ يقول القصّ، والمصغرة تُبنى تالياً.
        self._drop_fit(entry)
        self._rebuild_after_change(entry, fit=True)
        if old_thumb is not None and old_thumb != output and old_thumb.exists():
            old_thumb.unlink(missing_ok=True)
        return output
