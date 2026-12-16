"""الحالة المشتركة بين الشاشات، والمساعدات التي تستخدمها كلها."""

from __future__ import annotations

import contextlib
import errno
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import flet as ft

import failure_log
from core import (
    Entry,
    Library,
    describe_io_error,
    file_is_there,
    isolate_ltr,
    photo_count,
    progress_count,
    save_window_size,
    spot_count,
    window_size,
)
from thumbs import ThumbWorker
from ui.theme import (
    BG,
    BORDER,
    DANGER,
    MUTED,
    PRIMARY,
    TEXT,
)


def failed_name(report) -> str:
    """اسم أول صورة فشلت، معزولاً، أو «الصور» إن لم يُعرف اسمها."""
    return isolate_ltr(report.failure_name) if report.failure_name else "الصور"


def rtl_progress_bar(value: float | None = 0) -> ft.ProgressBar:
    """شريط تقدّم يمتلئ من اليمين، كما يُقرأ العربي.

    Flet يملأ الشريط من اليسار ولو كانت الصفحة اتجاهها عربي: قيس على الشاشة
    عند 50% وعند 90%، فكان الجزء الممتلئ ملتصقاً بالطرف الأيسر والفراغ على
    اليمين، وهو عكس ما يتوقعه من يقرأ من اليمين. ``rtl=True`` على الشريط نفسه
    يقلبه، فيصير الامتلاء من اليمين. كل شريط في التطبيق يُبنى من هنا، فإذا
    احتاج حوار جديد شريطاً لم يعد إلى الاتجاه المعاكس سهواً.
    """
    return ft.ProgressBar(value=value, color=PRIMARY, bgcolor=BORDER, rtl=True)


@dataclass(frozen=True)
class IntegrityRow:
    """سطر واحد في تقرير المكتبة: ما وجده، وما يعنيه، والزرّ الذي يصلحه.

    ثلاثة أجزاء لا أقل: بلا «ما يعنيه» يصير السطر رقماً يُقلق بلا سبب، وبلا
    زرّ يبقى القارئ يعرف ولا يستطيع أن يفعل. والسطر الذي لا معنى له ولا زرّ
    يُحذف أو يُدمج في سطر آخر، لا يُترك ليكثر العدد.
    """

    found: str
    meaning: str
    fix: str | None = None
    action: str | None = None


# زرّ لكل إصلاح موجود فعلاً في البرنامج، بالاسم لا بالوصف: الحارس يسأل
# ``hasattr`` عن الدالة، فزرّ يشير إلى لا شيء يُسقط الاختبار.
THUMBNAIL_FIX = "أعِد بناء المصغرات"
RECHECK_FIX = "افحص مرة أخرى"
RESCAN_FIX = "أعِد القراءة من القرص"


def integrity_rows(report) -> list[IntegrityRow]:
    """تقرير المكتبة سطراً سطراً، أو لا سطر حين لا شيء خطأ.

    المصغرات كلها في سطر واحد لأن معناها واحد والزرّ واحد: التفريق بين
    «ناقصة» و«قديمة» و«لم تُقس» يعطي ثلاثة أسطر تفعل الشيء نفسه.
    """
    rows: list[IntegrityRow] = []

    blind = list(getattr(report, "unreadable", None) or []) + list(
        getattr(report, "lost_folders", None) or []
    )
    if blind:
        unchecked = len(getattr(report, "unchecked", None) or [])
        meaning = "ما فيها لم يُنظر إليه أصلاً، فالأعداد أدناه أقلّ من الحقيقة"
        if unchecked:
            meaning += f"، ومنها {photo_count(unchecked)} في الفهرس لم تُقَس"
        rows.append(
            IntegrityRow(
                found=f"تعذّر فحص {spot_count(len(blind))} من المكتبة",
                meaning=meaning,
                fix=RECHECK_FIX,
                action="_start_integrity",
            )
        )

    if report.missing or report.known_missing:
        known = len(report.known_missing or [])
        if report.missing:
            found = (
                f"{photo_count(len(report.missing))} في الفهرس بلا ملف،"
                f" أوّلها «{report.missing[0]}»"
            )
            if known:
                found += f"، و{photo_count(known)} معروفة بأن ملفها غاب من قبل"
        else:
            found = (
                f"{photo_count(known)} معروفة بأن ملفها غائب من فحص سابق،"
                f" أوّلها «{report.known_missing[0]}»"
            )
        rows.append(
            IntegrityRow(
                found=found,
                meaning="بياناتها محفوظة: الاسم والقص والدوران، وملفها ليس في"
                " مكانه. لا شيء يعيده من هنا، فالقرار قرارك",
            )
        )

    returned = list(getattr(report, "returned", None) or [])
    if returned:
        rows.append(
            IntegrityRow(
                found=(
                    f"{photo_count(len(returned))} في الفهرس معلّمة بأن ملفها"
                    f" غائب وملفها في مكانه، أوّلها «{returned[0]}»"
                ),
                meaning="عاد الملف إلى مكانه والفهرس ما زال يجهل عودته:"
                " إعادة قراءة المجلد تُعيده ببياناته وقصّه ودورانه",
                fix=RESCAN_FIX,
                action="_rescan_from_disk",
            )
        )

    if report.untracked:
        rows.append(
            IntegrityRow(
                found=f"{photo_count(len(report.untracked))} في المجلد بلا صفّ"
                f" في الفهرس، أوّلها «{report.untracked[0]}»",
                meaning="ستدخل صوراً جديدة إن أعدت قراءة المجلد، وتعديلاتك"
                " القديمة عليها لا تعود معها",
                fix=RESCAN_FIX,
                action="_rescan_from_disk",
            )
        )

    if report.missing_in_trash:
        rows.append(
            IntegrityRow(
                found=f"{photo_count(len(report.missing_in_trash))} في السلة بلا"
                f" ملف، أوّلها «{report.missing_in_trash[0]}»",
                meaning="لا يمكن استعادتها، وما بقي منها هو بياناتها في الفهرس",
            )
        )

    # «لم تُقس» ليست «ناقصة أو قديمة». قيس (08:45) على مكتبة بشكل `v0.1.46`:
    # ثلاث صور ومصغراتها الثلاث موجودة وتُعرض، وكان السطر يقول «3 صور مصغرة
    # ناقصة أو قديمة… الشبكة تعرض فراغاً» — كذب يراه كل من يحدّث نسخته على أول
    # فحص. الناقص هو بصمة القياس وحدها.
    #
    # وسطر واحد لا سطران (`test_thumbnails_are_one_row_not_three`): الحالات
    # الثلاث معناها واحد وزرّها واحد. فالفرق في النصّ لا في العدد: حين يكون
    # النقص حقيقياً يُقال ما تعرضه الشبكة، وحين يكون القياس وحده يُقال إن
    # المصغرات موجودة وتُعرض.
    real = (
        list(report.no_thumbnail or [])
        + list(report.no_card or [])
        + list(report.stale_derived or [])
        + list(report.stale_settings or [])
        + list(report.orphan_backups or [])
    )
    unmeasured = list(report.unmeasured or [])
    if real or unmeasured:
        if real and unmeasured:
            # الحالتان معاً: العدد الكلي، ثم ما يخصّ كل نوع بصدق. الجمع بينهما
            # في «ناقصة أو قديمة» وحدها كان يصف مصغرة قائمة بأنها ناقصة.
            found = (
                f"{photo_count(len(real) + len(unmeasured))} تحتاج مصغرتها نظراً:"
                f" {photo_count(len(real))} ناقصة أو قديمة،"
                f" و{photo_count(len(unmeasured))} لم تُقس بعد"
            )
            meaning = (
                "الناقصة تعرض فراغاً أو صورة بمظهر قديم، والباقي مصغراته موجودة"
                " وتُعرض كما هي والناقص فيه القياس وحده؛ والصور الأصلية سليمة"
            )
        elif real:
            found = f"{photo_count(len(real))} مصغرة ناقصة أو قديمة"
            meaning = (
                "الشبكة تعرض فراغاً أو صورة بمظهر قديم، والصورة الأصلية"
                " سليمة ومكانها معروف"
            )
        else:
            found = f"{photo_count(len(unmeasured))} لم تُقس بعد"
            meaning = (
                "مصغراتها موجودة وتُعرض كما هي؛ الناقص أنها لم تُقس بعد تغيّر"
                " في البرنامج، وقياسها لا يمسّ صورك"
            )
        rows.append(
            IntegrityRow(
                found=found,
                meaning=meaning,
                fix=THUMBNAIL_FIX,
                action="_start_rebuild",
            )
        )
    return rows


def matters_sentence(count: int) -> str:
    """كم أمراً يحتاج نظره، بصيغة عربية صحيحة وبأرقام لاتينية.

    واحد واثنان لهما صيغتهما، و3-10 جمع، و11+ مفرد منصوب. والسطر لا يسمّي
    شيئاً: الأسماء والأعداد التفصيلية في الأسطر تحته، والقول مرتين يجعل
    القارئ يشكّ أن الاثنين يقولان شيئين مختلفين.
    """
    if count == 1:
        return "أمر واحد يحتاج نظرتك"
    if count == 2:
        return "أمران يحتاجان نظرتك"
    if 3 <= count <= 10:
        return f"{count} أمور تحتاج نظرتك"
    return f"{count} أمراً يحتاج نظرتك"


def integrity_headline(report) -> str:
    """السطر الواحد فوق الأسطر: عدد ما يحتاج نظره، أو جملة الاتفاق وحدها.

    لا يُقال في السطر ما تقوله الأسطر تحته. مكتبة سليمة: جملة الاتفاق وحدها
    ولا أسطر.
    """
    rows = integrity_rows(report)
    if not rows:
        return integrity_sentence(report)
    return matters_sentence(len(rows))


def integrity_sentence(report) -> str:
    """جملة واحدة تقول ما وجده فحص المكتبة، أو أن الفهرس والقرص اتفقا.

    الأعداد كلها من عدّادات ``core``، والأرقام لاتينية كما في بقية الواجهة،
    وأول اسم يُذكر لأن العدد وحده لا يقول أي صورة. والجملة تقول إن الفحص لا
    يصلح شيئاً، لأن من يقرأ «تعذّر» يبحث عن زر إصلاح.
    """
    if report.clean:
        if report.known_missing:
            # «متفقان» صحيح و«بلا خلل» كذب: الصور التي عرف الفهرس غيابها ليست
            # في مكانها، وهي ليست خللاً جديداً لأن الفحص السابق قالها. وكانت
            # الجملة تقول «بلا خلل» وتعدّ الباقي وحده.
            return (
                f"الفهرس والقرص متفقان في {photo_count(report.rows, accusative=True)}،"
                f" و{photo_count(len(report.known_missing))} معروفة بأن ملفها غائب"
                f" من فحص سابق، أوّلها «{report.known_missing[0]}»."
                " الفحص لا يصلح شيئاً."
            )
        return f"الفهرس والقرص متفقان: {photo_count(report.rows)} بلا خلل."
    # سطر لكل فكرة، لا أربع أفكار في سطر واحد: القارئ هنا قلق أصلاً. التأهيل
    # أولاً، ثم ما ينطبق عليه، ثم الطمأنة آخراً.
    parts: list[str] = []
    if getattr(report, "unreadable", None):
        parts.append(
            f"تعذّر فحص {spot_count(len(report.unreadable))} من المكتبة، فما فيه"
            " لم يُفحص والأعداد التالية أقلّ من الحقيقة."
        )
    if getattr(report, "unchecked", None):
        parts.append(
            f"{photo_count(len(report.unchecked))} في الفهرس داخل موضع لم يُفحص،"
            f" أوّلها «{report.unchecked[0]}»، ولا يُقال عن ملفها إنه غائب."
        )
    if report.known_missing:
        parts.append(
            f"{photo_count(len(report.known_missing))} معروفة بأن ملفها غائب"
            f" من فحص سابق، أوّلها «{report.known_missing[0]}»"
        )
    if getattr(report, "returned", None):
        parts.append(
            f"{photo_count(len(report.returned))} في الفهرس معلّمة بأن ملفها"
            f" غائب وملفها في مكانه، أوّلها «{report.returned[0]}»"
        )
    if report.missing:
        parts.append(
            f"{photo_count(len(report.missing))} في الفهرس بلا ملف،"
            f" أوّلها «{report.missing[0]}»"
        )
    if report.untracked:
        parts.append(
            f"{photo_count(len(report.untracked))} في المجلد بلا صفّ في الفهرس،"
            f" أوّلها «{report.untracked[0]}»"
        )
    if report.missing_in_trash:
        parts.append(
            f"{photo_count(len(report.missing_in_trash))} في السلة بلا ملف،"
            f" أوّلها «{report.missing_in_trash[0]}»"
        )
    if report.no_thumbnail:
        parts.append(
            f"{photo_count(len(report.no_thumbnail))} بلا مصغرة،"
            f" أوّلها «{report.no_thumbnail[0]}»"
        )
    if report.no_card:
        parts.append(
            f"{photo_count(len(report.no_card))} مصغرتها موجودة وبطاقتها غائبة،"
            f" أوّلها «{report.no_card[0]}»"
        )
    if report.stale_derived:
        parts.append(
            f"{photo_count(len(report.stale_derived))} مصغرتها أقدم من صورتها،"
            f" أوّلها «{report.stale_derived[0]}»"
        )
    if report.stale_settings:
        parts.append(
            f"{photo_count(len(report.stale_settings))} مصغرتها بُنيت بإعدادات"
            f" غير الحالية، أوّلها «{report.stale_settings[0]}»"
        )
    if report.unmeasured:
        parts.append(
            f"{photo_count(len(report.unmeasured))} لم تُقس مصغرتها بعد"
            f" (تُقاس عند بنائها من جديد)"
        )
    if report.orphan_backups:
        parts.append(
            f"{photo_count(len(report.orphan_backups))} بقايا إعادة بناء لم تكتمل،"
            f" أوّلها «{report.orphan_backups[0]}»"
        )
    if report.lost_folders:
        parts.append(
            f"تعذّرت قراءة {photo_count(len(report.lost_folders))} من المجلدات،"
            " فما فيها لم يُقارَن"
        )
    return "\n".join(parts) + "\nالفحص لا يصلح شيئاً ولا يمسّ صورة."


# ``file_is_there`` انتقلت إلى ``core``: النواة تسأل السؤال نفسه حين تُصحّح
# التواريخ، والقاعدة تُكتب مرة واحدة. ويُعاد تصديرها من هنا كما كانت.


def scan_result_sentence(added: int, report) -> str:
    """جملة واحدة لنتيجة فحص: قرأ كم، وأضاف كم، وتغيّر كم.

    مكان واحد لكل من يقول نتيجة فحص — الشاشة، والإعدادات، وبدء التشغيل — لأن
    ثلاثة أسطر لثلاثة مواضع تعني ثلاثة أشكال للخبر نفسه.
    """
    checked = getattr(report, "checked", 0) if report is not None else 0
    planned = getattr(report, "planned", 0) if report is not None else 0
    head = f"تم الفحص: قُرئت {photo_count(checked)}"
    if planned and planned != checked:
        head += f" من {photo_count(planned, accusative=True)}"
    parts: list[str] = []
    if added:
        parts.append(f"أُضيفت {photo_count(added)}")
    changed = getattr(report, "changed", 0) if report is not None else 0
    if changed:
        parts.append(f"تغيّر محتوى {photo_count(changed, accusative=True)}")
    if report is not None and getattr(report, "partial", False):
        parts.append("لم تُفحص المكتبة كلها")
    if not parts:
        return f"{head}، ولم يُضَف شيء، ولم يتغيّر شيء"
    return f"{head}، و" + "، و".join(parts)


GONE_FILE = "ملفها غائب من القرص"


def gone_action_text(action: str, entry) -> str:
    """جملة واحدة لكل فعل يقع على صورة ذهب ملفها.

    أربعة أزرار كانت تقول أربع صيغ: «اختفى الملف أو المجلد»، «تعذّر…».
    والقارئ يرى الفعل الذي ضغطه، ثم الجملة نفسها في كل مسار، فيعرف أن السبب
    واحد لا أربعة.
    """
    return (
        f"تعذّر {action} «{photo_label(entry)}»: {GONE_FILE}."
        " أعد التحديث ليُقرأ ما بقي."
    )


def gone_batch_text(action: str, gone: list) -> str:
    """كل ما اختير ملفه غائب: العدد، والجملة الواحدة، وأوّل اسم، والمخرج."""
    first = f"، أوّلها «{photo_label(gone[0])}»" if gone else ""
    return (
        f"تعذّر {action} {photo_count(len(gone))}: {GONE_FILE}{first}."
        " أعد التحديث ليُقرأ ما بقي."
    )


def stopped_before_any(action: str, nothing_happened: str) -> str:
    """إيقاف وقع قبل أول عنصر: يُقال، لا يُسكت عنه.

    حوار التقدّم يُغلق عند الإيقاف، وسطر «جارٍ الإيقاف» كان فيه. فمن ضغط
    «إيقاف» قبل أن تبدأ الصورة الأولى لم يرَ شيئاً بعدها، كأن الضغط لم يقع.
    """
    return f"أُوقف {action} قبل أن يبدأ: {nothing_happened}، ولم يتغيّر شيء"


def photo_label(entry) -> str:
    """اسم ملف الصورة كما هو على القرص، لا الاسم المعروض في الشبكة.

    رسالة الفشل وسطر السجل يقولا الملف الذي تعذّر، وما يبحث عنه صاحبه على
    القرص اسمه لا عنوان بطاقته؛ وباسم واحد في كل المسارات يقرأ السطران
    بعضهما: مسار المصغرة كان يمرّر اسم الملف، وبقية المسارات الاسم المعروض.
    """
    return Path(entry.rel_path).name


def failure_text(
    action: str,
    error: BaseException,
    name: str = "",
    *,
    place: str = "مجلد المكتبة",
    pick_another: str = "من الإعدادات",
    way_out: str = "",
) -> str:
    """رسالة فشل واحدة: ما جرى، ولماذا بلغة المستخدم، وعلى أي صورة.

    ``{exc}`` الخام كان يضع نص النظام الإنجليزي داخل جملة عربية
    ("[Errno 28] No space left on device")، بلا اسم الصورة وبلا مخرج. كل رسالة
    فشل في التطبيق تمر من هنا، والسبب المعروف يأتي معه طريقه للخروج.
    """
    # سطر في سجل الفشل قبل أي شيء: الشاشة تقول ما يعمله، والسجل يحمل النوع
    # والنصّ الخام لمن يقرأه بعد شهور - وهو ما يجعل الجملة العامة قابلة
    # للتشخيص. و``record`` لا يرفع أبداً، فنداؤه هنا آمن.
    failure_log.record(action, error, name)
    # مخرج يمرّره من يعرف الحالة بعينها: يُقرأ قبل أن يُحسب المخرج العام،
    # وإلا خلط الاثنان فراغاً زائداً في السطر.
    given = way_out
    reason = describe_io_error(error, place)
    code = getattr(error, "errno", None)
    if getattr(error, "winerror", None) in (32, 33):
        # ملف مفتوح في برنامج آخر: الطريق هو إغلاقه، لا تغيير مجلد المكتبة.
        way_out = " أغلق البرنامج الذي يفتحه ثم أعد المحاولة."
    elif code == errno.ENOSPC:
        way_out = " فرّغ مساحة ثم أعد المحاولة."
    elif code in (errno.EACCES, errno.EPERM, errno.EROFS):
        way_out = f" اختر مجلداً آخر {pick_another} أو عدّل صلاحيته."
    elif code == errno.ENOENT:
        way_out = " أعد التحديث ليُقرأ ما بقي."
    elif isinstance(error, sqlite3.Error):
        text = str(error).lower()
        if "full" in text:
            way_out = " فرّغ مساحة على القرص ثم أعد المحاولة."
        elif "lock" in text or "busy" in text:
            way_out = " أغلق النوافذ الأخرى التي تستخدم المكتبة ثم أعد المحاولة."
        elif "readonly" in text or "read-only" in text:
            way_out = " انقل مجلد المكتبة إلى مكان تكتب فيه، أو عدّل صلاحيته."
        else:
            way_out = ""
    else:
        way_out = ""
    where = f" «{isolate_ltr(name)}»" if name else ""
    if given:
        # القاعدة: مخرج واحد ينفع في هذه الحالة وحدها؛ ومخرج لا ينفع يُحذف
        # ولا يُترك ليملأ السطر.
        return f"تعذر {action}{where}: {reason}. {given}"
    return f"تعذر {action}{where}: {reason}.{way_out}"


# فاصل تحديث شريط التقدّم: قراءة حديثة بلا طابور يتخلّف عن العمل.
PROGRESS_INTERVAL_MS = 100


# الأزرار التي تكتب: تُعطّل في وضع «للعرض فقط» بدل أن تُترك تفشل واحدة واحدة.
# القائمة تُسمّى بمعالجاتها لا بنصوصها: النصّ يُترجم ويُعاد صياغته، واسم
# المعالج هو الهوية. ومن أضاف زرّاً كاتباً ولم يضف معالجه هنا، لا يُعطَّل -
# والحارس `tests/test_write_buttons_are_greyed_in_read_only.py` يضغط الأزرار
# ويعدّها، فالمعيار هو ما يقع لا ما هو مكتوب.
READ_ONLY_WHY = (
    "المكتبة مفتوحة للعرض فقط، فلا يُحفظ تغيير. ابنِ فهرساً جديداً أو انسخ "
    "المكتبة إلى مجلد يُكتب فيه من شريط التحذير."
)

# تعطيل يُرى: قياس 01:49 أن `disabled` وحدها لا تغيّر لوناً على الشاشة.
DISABLED_OPACITY = 0.38

WRITE_HANDLERS = frozenset(
    {
        "_on_add",
        "_on_import",
        "_add_paths",
        "open_import_dialog",
        "_batch_rotate",
        "_batch_crop",
        "_batch_delete",
        "_batch_move_to_category",
        "_batch_date_dialog",
        "_save_crop",
        "_save_crop_frame",
        "_rotate",
        "_straighten",
        "_save_date",
        "_read_date_from_name",
        "_on_create_category",
        "_on_rename_category",
        "_on_delete_category",
        "_restore_from_trash_dialog",
        "_purge_from_trash_dialog",
        "_confirm_purge",
        "_empty_trash",
        "_start_rebuild",
        "_rescan_from_disk",
        "_clear_previews",
        "_apply_colour_grid",
        "_link_duplicates",
        "_unlink_duplicate",
        "_retry_missing_thumbs",
        "_retry_failed_thumbs",
        "_apply_bulk_date",
        # معالجات محلية (closure) داخل الشاشات والحوارات: أسماؤها هي ما تحمله
        # اللامدا، وهي التي تُضغط فعلاً في شاشة التفاصيل والسلة والقصّ.
        # قيس (02:01): شاشة التفاصيل كلها كانت مفعّلة في «للعرض فقط» - حذف
        # وإعادة تسمية ونقل وربط كتكرار وقصّ المصغرة - لأن أسماءها المحلية لم
        # تكن في القائمة، فلم يُعطّل منها شيء.
        "delete",
        "rename",
        "move",
        "link",
        "unlink",
        "fix_date",
        "save",
        "confirm",
        "confirm_empty",
        "ask_empty",
        "purge",
        "restore",
        "take_from_name",
        # فتح شاشة القصّ من التفاصيل: بابُ كتابة، فتحُه في «للعرض فقط» طريق
        # مسدود (شاشة تُفتح وزرّ حفظها معطّل).
        "crop",
        "open_single_crop",
        # «تصدير» في التفاصيل يكتب بجوار الصورة (داخل المكتبة)؛ و«تصدير إلى
        # مجلد» يمر بمعالج آخر ويبقى مفعّلاً.
        "export",
    }
)


def handler_names(control) -> set[str]:
    """أسماء المعالجات التي يناديها زرّ: دالة مسماة، أو لامدا تعرفها بأسمائها."""
    callback = getattr(control, "on_click", None)
    if callback is None:
        return set()
    name = getattr(callback, "__name__", "")
    names = {name} if name and name != "<lambda>" else set()
    code = getattr(callback, "__code__", None)
    if code is not None:
        names |= set(code.co_names)
    return names


def walk_controls(root) -> list:
    """كل عناصر التحكّم تحت جذر، بما فيها الأزرار داخل الحوارات والصفوف."""
    seen: set[int] = set()
    found: list = []
    stack = [root] if not isinstance(root, (list, tuple)) else list(root)
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, (list, tuple)):
            stack.extend(node)
            continue
        if isinstance(node, ft.Control):
            found.append(node)
        for attr in ("content", "controls", "actions", "leading", "trailing"):
            child = getattr(node, attr, None)
            if isinstance(child, (list, tuple)):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


class ScreenBase:
    """يعلن ما تتشاركه الشاشات، ويعرّف المساعدات المشتركة."""

    _background_scan: Any
    _capture_flow: Any
    tile_index: Any
    _badges: Any
    _card_slots: Any
    _crop_dims: Any
    _crop_source: Any
    _crop_start: Any
    _exclude: Any
    _loaded: Any
    _on_add: Any
    _failed_root: Any
    _import_bar: Any
    _import_status: Any
    _import_stop: Any
    _startup_error: Any
    open_import_dialog: Any
    # حوارات الاستيراد والإضافة المتعددة: تعيش في ui/bulk.py وتُنادى من هنا.
    _start_import: Any
    _start_bulk_add: Any
    open_library_dialog: Any
    _refresh_after_background: Any
    _focus_action: Any
    _picker_note: str | None
    _search_timer: Any
    _start_background_scan: Any
    _scan_in_thread: Any
    _finish_library_path_rescan: Any
    _total: Any
    active_category: Any
    count_text: Any
    crop_queue: Any
    crop_total: Any
    crop_rect: Any
    current: Any
    file_picker: Any
    grid: Any
    hide_duplicates: Any
    instance_lock: Any
    library: Library
    list_area: Any
    page: ft.Page
    pending_source: Any
    query: Any
    return_to_detail: Any
    select_mode: Any
    selected: Any
    root: Any
    search_field: Any
    selection_label: Any
    thumbs: ThumbWorker

    def grey_out_writers(self, controls) -> None:
        """يعطّل أزرار الكتابة حين تكون المكتبة للعرض فقط، ويقول السبب في تلميحها.

        المنع في النواة قائم قبل ذلك (كل كاتب يرفض بجملة عربية)، وهذا يمنع
        الضغط نفسه: زرّ يُضغط ثم يُرفض يبدو عطلاً، وزرّ معطّل بتلميحه يبدو
        حالاً. ويُترك الزرّ ظاهراً لا مخفيّاً: من يبحث عن «حذف» يجده ويعرف
        لماذا لا يعمل، بدل أن يظنّ الشاشة ناقصة.
        """
        if not getattr(self.library, "read_only", False):
            return
        for control in walk_controls(controls):
            if handler_names(control) & WRITE_HANDLERS:
                control.disabled = True
                # والتعطيل يُرى: `disabled` وحدها في الشجرة لا تغيّر بكسلًا،
                # و`style=ft.ButtonStyle(color=...)` يغلب لون التعطيل من السمة
                # فبقي الزرّ البرتقالي برتقالياً وهو لا يعمل (قيس 01:49 في
                # صورة). فالشفافية تنزل بالزرّ كلّه على أي خلفية - فاتحة أو
                # داكنة - بلا معرفة الخلفية.
                control.opacity = DISABLED_OPACITY
                control.tooltip = READ_ONLY_WHY

    def open_single_crop(self, entry: Entry, return_to_detail: bool) -> None:
        """قصّ صورة واحدة، ويقول سبب تعذّره بدل زرّ بلا أثر."""
        try:
            self._open_single_crop(entry, return_to_detail)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح القص", exc))

    def _open_single_crop(self, entry: Entry, return_to_detail: bool) -> None:
        """قصّ صورة واحدة: لا طابور، ولا عدد من مجموعة سابقة.

        حالة المجموعة تُمسح هنا لا في شاشة القص: `crop_total` يبقى كما تركه
        الطابور بعد أن يفرغ، فمن يفتح صورة واحدة بعده كان يقرأ عدّاد مجموعة
        قديمة. والمسح في المدخل يجعل كل من يفتح صورة واحدة يقول ذلك.
        """
        if not file_is_there(entry):
            # زرّ القصّ معطّل في شاشة التفاصيل، وهذا حارس للطريق الآخر
            # (طابور، أو نداء مباشر): الفعل لا يمكن أن ينجح، فيُقال قبل فتح
            # شاشة قصّ على صورة ليست هناك.
            self._error(gone_action_text("فتح القص", entry))
            return
        self.crop_queue.clear()
        self.crop_total = 0
        self.show_crop(entry, return_to_detail=return_to_detail)

    def _advance_crop_queue(self) -> None:
        """ينتقل إلى الصورة التالية في قص مجموعة، أو يرجع إلى المكتبة.

        الصورة التي ذهب صفّها أو ملفها تُتخطّى هنا ولا تُفتح: ``show_crop``
        تفشل بعد أن تضبط ``current``، فتظل الشاشة تعرض الصورة السابقة والعمل
        يقع على التالية، والعدّاد يحسبها مقصوصة. وتُقال مرة واحدة، ويُطرح
        عددها من المقام فلا يقول الشريط «3 من 3» وقد قُصّت اثنتان.
        """
        gone: list = []
        while self.crop_queue:
            following = self.crop_queue.pop(0)
            if following.rel_path not in self.library.entries:
                self.crop_total = max(0, self.crop_total - 1)
                continue
            if not file_is_there(following):
                gone.append(following)
                self.crop_total = max(0, self.crop_total - 1)
                continue
            # keep_view: خطوة داخل مجموعة، فالتكبير يتبع الصورة التالية إن
            # كانت بالحجم نفسه. فتح جديد من المكتبة لا يمرّ من هنا.
            self.show_crop(
                following, return_to_detail=self.return_to_detail, keep_view=True
            )
            if gone:
                self._toast(self._gone_sentence(gone))
            return
        # المجموعة انتهت: لا مقام يبقى معلّقاً لشاشة قصّ قادمة.
        self.crop_total = 0
        self.show_library()
        if gone:
            self._toast(self._gone_sentence(gone))

    def _configure_page(self) -> None:
        page = self.page
        page.title = "مكتبة الصور"
        page.rtl = True
        page.padding = 0
        page.bgcolor = BG
        page.theme_mode = ft.ThemeMode.LIGHT
        # المقاس من الإعدادات لا من ثابت في الشيفرة: نافذة تفتح دائماً بالحجم
        # نفسه لا تتذكّر ما كبّرها به المستخدم.
        width, height = window_size()
        page.window.width = width
        page.window.height = height
        page.window.min_width = 920
        page.window.min_height = 640
        page.window.on_event = self._on_window_event

    def _on_window_event(self, event) -> None:
        """المقاس يُحفظ عند الإغلاق: غداً تفتح النافذة بالحجم الذي أُغلقت به."""
        try:
            if getattr(event, "type", None) == ft.WindowEventType.CLOSE:
                save_window_size(self.page.window.width, self.page.window.height)
        except Exception:  # noqa: BLE001 - حفظ مقاس لا يُسقط برنامجاً
            pass

    # ------------------------------------------------------------------
    # الحوارات: تُفتح وتُغلق بالكائن، لا بـ«آخر ما فُتح»
    # ------------------------------------------------------------------
    @property
    def _open_dialogs(self) -> list:
        dialogs = self.__dict__.get("_open_dialogs_stack")
        if dialogs is None:
            dialogs = []
            self.__dict__["_open_dialogs_stack"] = dialogs
        return dialogs

    def open_dialog(self, dialog):
        """يعرض حواراً ويتذكّره، ويعيده. الإغلاق بعد ذلك بـ``close_dialog``.

        ``page.pop_dialog`` يُغلق أعلى حوار **مفتوح**، لا الحوار الذي فتحه
        العمل. فرسالة عابرة (SnackBar) تصل أثناء الحوار تصير هي الأعلى،
        فيُغلقها الإنهاء ويبقى الحوار معلّقاً مفتوحاً. قيس ذلك مرتين: على
        حوار التقدّم (بقي مفتوحاً بعد نهاية العمل) وعلى سطر «جارٍ الإيقاف».
        """
        # وكل حوار كذلك: أزراره تُعطّل قبل أن تُعرض، لا بعد أن تُضغط.
        self.grey_out_writers(dialog)
        self.page.show_dialog(dialog)
        # ``open`` يُضبط هنا صريحاً: Flet تضبطه في ``show_dialog``، وصفحة
        # اختبار قد لا تفعل، فيقرأ ``close_dialog`` حواراً مفتوحاً كمغلق.
        dialog.open = True
        self._open_dialogs.append(dialog)
        return dialog

    def close_dialog(self, dialog=None) -> None:
        """يُغلق الحوار الذي فتحه هذا العمل، لا رسالة عابرة جاءت فوقه."""
        target = dialog
        if target is None:
            # الأعلى في مكدّسنا الذي ما زال مفتوحاً: الرسائل العابرة لا تدخله.
            while self._open_dialogs:
                candidate = self._open_dialogs.pop()
                if getattr(candidate, "open", False):
                    target = candidate
                    break
        elif target in self._open_dialogs:
            self._open_dialogs.remove(target)
        if target is None:  # pragma: no cover - لا حوار مفتوح لنا
            return
        with contextlib.suppress(Exception):  # pragma: no cover - أُغلق سابقاً
            target.open = False
            target.update()
        # صفحة الاختبار تحتفظ بالحوار في قائمتها: يُزال منها كما تفعل Flet
        # عند الردّ (on_dismiss)، وإلا قرأ الاختبار حواراً مغلقاً كأنه معروض.
        stack = getattr(self.page, "dialogs", None)
        if isinstance(stack, list) and target in stack:
            stack.remove(target)

    def _abort_progress(self, message: str) -> None:
        """فشل في خيط العمل: يُغلق حوار التقدّم ويُقال السبب.

        كل دفعة تعمل في خيط وتفتح حوار تقدّم. ونداء المكتبة بلا حارس يعني:
        الحوار يبقى مفتوحاً بشريط لا ينتهي، ولا كلمة — أسوأ من رسالة فشل،
        لأن الزرّ الذي ضُغط لا ينتهي ولا يقول شيئاً.
        """
        self.close_progress_dialog()
        self._error(message)

    def _toast(self, message: str, error: bool = False) -> None:
        self.page.show_dialog(
            ft.SnackBar(
                content=ft.Text(message, color="#FFFFFF"),
                bgcolor=DANGER if error else "#0F172A",
            )
        )

    def _toast_undo(self, message: str, on_undo) -> None:
        """رسالة قصيرة مع زر تراجع: الحذف لا يصبح نهائياً بلا رجعة."""
        self.page.show_dialog(
            ft.SnackBar(
                content=ft.Text(message, color="#FFFFFF"),
                bgcolor="#0F172A",
                action="تراجع",
                on_action=lambda _event: on_undo(),
                duration=10000,
            )
        )

    def _error(self, message: str) -> None:
        self._toast(message, error=True)

    # ------------------------------------------------------------------
    # حوار العمل الطويل: شريط، وعدّ، واسم في سطره، وإيقاف
    # ------------------------------------------------------------------
    def on_ui_thread(self, callback) -> None:
        """ينفّذ ما يلمس الشاشة على خيط الواجهة، لا على خيط العمل.

        Flet يقود الواجهة من حلقة الأحداث: حوار أو رسالة تُرفع من خيط خلفي لا
        تصل إلى الشاشة (قيس: نافذة من خيط لا تظهر، ونفسها من الحلقة تظهر،
        والشاشة نفسها في الحالتين). كل ما يلمس الشاشة من داخل عمل خلفي يمر من
        هنا، فيصل. وبلا حلقة (صفحة اختبار) يُنفّذ فوراً.
        """
        loop = getattr(self.page, "loop", None)
        if loop is None or not loop.is_running():
            callback()
            return
        loop.call_soon_threadsafe(callback)

    def progress_dialog(
        self, title: str, total: int
    ) -> tuple[ft.ProgressBar, ft.Text, ft.Text, threading.Event]:
        """حوار عمل طويل: شريط بعرض الحوار، وعدّ، واسم في سطره، وإيقاف.

        الاسم لا يُدمج في سطر العدّ: اسم طويل كان يمدّ السطر إلى حد البطاقة
        فيُقطع بلا علامة، ويخلط العربية بالاسم اللاتيني في سطر واحد. هنا سطر
        مستقل، من اليسار، مقطوع بعلامة، ونصه الكامل في التلميح.
        """
        stop = threading.Event()
        bar = rtl_progress_bar(0)
        count = ft.Text(progress_count(0, total), size=12, color=MUTED)
        name = ft.Text(
            "",
            size=11,
            color=MUTED,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
            text_align=ft.TextAlign.LEFT,
        )
        dialog = ft.AlertDialog(
                title=ft.Text(title),
                content=ft.Column(
                    [bar, count, name],
                    tight=True,
                    spacing=6,
                    width=380,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                actions=[
                    ft.TextButton(
                        "إيقاف",
                        on_click=lambda _event: self.stop_progress(stop, count),
                    )
                ],
        )
        # الحوار نفسه يُحفظ في مكدّس الحوارات: إنهاؤه يُغلقه بعينه.
        self.open_dialog(dialog)
        return bar, count, name, stop

    def close_progress_dialog(self) -> None:
        """اسم قديم لـ``close_dialog``: حوار التقدّم يُغلق بعينه."""
        self.close_dialog()

    def stop_progress(self, stop: threading.Event, count: ft.Text) -> None:
        stop.set()
        count.value = "جارٍ الإيقاف بعد الصورة الحالية …"
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.page.update()

    def _on_key_down(self, event: ft.KeyDownEvent) -> None:
        """Enter وSpace يُنشّطان العنصر الذي يحمل التركيز، كما يفعل النقر.

        الفعل يُسجَّل عند وصول التركيز (on_focus) ويُنسى عند مغادرته، فلا
        يُنشَّط عنصر قديم بعد أن انتقل التركيز إلى مكان لا فعل له، ولا يعمل
        المفتاح داخل حقل نص: الحقل يستهلك المفتاح، والفعل هنا `None`.

        المستمع الذي ينادي هذه الدالة حول الشبكة وحول قائمة التصنيفات، لا حول
        الجذر: مستمع حول الجذر يسلخ عن الصفحة ارتفاعها المحدود فيختفي الشريط
        الجانبي (docs/measuring-ui.md).
        """
        if event.key not in ("Enter", "NumpadEnter", " ", "Space", "Spacebar"):
            return
        action = getattr(self, "_focus_action", None)
        if action is None:
            return
        action()

    def _picker_unavailable(
        self, what: str, alternative: str | None = None
    ) -> None:
        """يقول في مكانه إن نافذة الاختيار لا تفتح، وما البديل الذي يعمل.

        الرسالة العابرة تختفي قبل أن تُقرأ، والزرّ الذي لا يفعل شيئاً يُقرأ
        كعطل. والسبب يُقال كما هو: هذه البيئة لا توفّر نافذة اختيار، بلا اسم
        تقني لا يعني القارئ شيئاً. والبديل يُذكر فقط إن كان يعمل بلا نافذة،
        وإلا قيل إن هذا الإجراء يحتاج نافذة اختيار لا تفتح هنا.
        """
        lines: list[ft.Control] = [
            ft.Text(
                f"لم تُفتح نافذة اختيار {what}: هذه البيئة لا توفّر نافذة "
                "اختيار ملفات أو مجلدات.",
                size=13,
                color=TEXT,
            )
        ]
        lines.append(
            ft.Text(
                alternative
                or "وهذا الإجراء يحتاج نافذة اختيار، فلا طريق إليه هنا الآن.",
                size=12,
                color=MUTED,
            )
        )
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text("منتقي الملفات لا يفتح"),
                content=ft.Column(lines, tight=True, spacing=8, width=380),
                actions=[
                    ft.TextButton(
                        "حسناً", on_click=lambda _event: self.close_dialog()
                    )
                ],
            )
        )

    def progress_reporter(
        self,
        bar: ft.ProgressBar,
        count: ft.Text,
        name: ft.Text,
        stop: threading.Event | None = None,
        interval_ms: int = PROGRESS_INTERVAL_MS,
    ):
        """يبلّغ عن التقدّم من خيط العمل إلى الشاشة، عبر حلقة الأحداث.

        ``page.update`` من خيط العمل لا تُكمل: قيس على الإفراغ — الحوار يظهر،
        والعدد لا يتحرك، ولا خطأ ولا استثناء في الخيط، والعمل نفسه يمشي كاملاً
        إذا نُودي على خيط الواجهة. فكل الكتابة هنا تمر بـ on_ui_thread، كما في
        تقدّم التحديث والتحقق.

        والإبلاغ مقيَّد بفاصل: بلا الفاصل يُطابَر كل ملف بتحديث كامل، فتتكدّس
        ألفا تحديث في الطابور وتُعرض بعد انتهاء العمل — شاشة تقول ٦٥٩ من ٢٠٠٠
        عن فحصٍ انتهى منذ ثوانٍ، وزرّ إيقاف لا يوقف شيئاً لأن ما يراه قد وقع.
        الشاشة الآن تقرأ الحاضر: تتخلّف عن العمل بفاصل واحد على الأكثر، والصورة
        الأخيرة تُرسم دائماً كي ينتهي الحوار على العدد النهائي.
        """
        lock = threading.Lock()
        last_drawn = [0.0]

        def report(done: int, total: int, label: str) -> None:
            # بعد الإيقاف لا يُرسم شيء: سطر «جارٍ الإيقاف بعد الصورة الحالية»
            # يكتبه ``stop_progress``، ونداء تقدّم بعده كان يمحوه ويعيد الرقم
            # («8 من 8») فيقرأ المستخدم أن العمل بلغ آخره وهو يقف. قيس ذلك في
            # حوار الاستيراد: بعد الضغط بثانية صار النصّ «8 من 8».
            if stop is not None and stop.is_set():
                return
            now = time.monotonic() * 1000.0
            finished = bool(total) and done >= total
            with lock:
                if not finished and now - last_drawn[0] < interval_ms:
                    return
                last_drawn[0] = now

            def draw() -> None:
                bar.value = (done / total) if total else None
                count.value = progress_count(done, total)
                name.value = label
                name.tooltip = label or None
                with contextlib.suppress(Exception):  # pragma: no cover - أُغلقت
                    self.page.update()

            self.on_ui_thread(draw)

        return report

    # ------------------------------------------------------------------
    # أدوات بناء مشتركة
    # ------------------------------------------------------------------

    @staticmethod
    def _button_style(
        color: str = PRIMARY, radius: int = 12, text_color: str = "#FFFFFF"
    ) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            bgcolor=color,
            color=text_color,
            shape=ft.RoundedRectangleBorder(radius=radius),
            padding=ft.Padding.symmetric(horizontal=18, vertical=14),
        )

    @staticmethod
    def _outline_style(radius: int = 12) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=radius),
            padding=ft.Padding.symmetric(horizontal=16, vertical=14),
        )

    @staticmethod
    def _input_border(radius: int = 12) -> dict:
        """حدود حقول الإدخال العادية وعند التركيز (بديل الخصائص المهجورة)."""
        return {
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                border_radius=radius, side=ft.BorderSide(1, BORDER)
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                border_radius=radius, side=ft.BorderSide(2, PRIMARY)
            ),
        }

    def _page_shell(
        self,
        *controls: ft.Control,
        scroll: bool = False,
        footer: ft.Control | None = None,
    ) -> ft.Container:
        """إطار موحّد لكل شاشة، مع تمرير اختياري عند ضيق النافذة.

        ``footer`` يُثبَّت في أسفل الشاشة خارج منطقة التمرير، فلا تستطيع أي
        إضافة إلى المحتوى أن تدفع أزرار الإنهاء خارج النافذة. هذا ما حدث في
        شاشة القص: شريط التسوية أضاف ارتفاعاً فاختفى زر الحفظ أسفل الشاشة.
        """
        # الأزرار الكاتبة تُعطّل هنا مرة واحدة لكل شاشة تمرّ من هذا الإطار:
        # التعطيل عند الضغط يبدو عطلاً، والتعطيل عند الرسم يبدو حالاً.
        self.grey_out_writers(list(controls) + ([footer] if footer is not None else []))
        if footer is None:
            body: ft.Control = ft.Column(
                list(controls),
                expand=True,
                spacing=16,
                scroll=ft.ScrollMode.AUTO if scroll else None,
            )
        else:
            body = ft.Column(
                [
                    ft.Column(
                        list(controls),
                        expand=True,
                        spacing=16,
                        scroll=ft.ScrollMode.AUTO,
                    ),
                    footer,
                ],
                expand=True,
                spacing=12,
            )
        return ft.Container(
            expand=True,
            padding=ft.Padding.all(22),
            content=body,
        )

    def _scrolling_shell(self, *controls: ft.Control) -> ft.Container:
        """إطار قابل للتمرير، مناسب للنماذج والشاشات ذات الارتفاع الثابت."""
        return self._page_shell(*controls, scroll=True)

    def _back_row(self, title: str, on_back, extra: list[ft.Control] | None = None):
        return ft.Row(
            [
                ft.TextButton(
                    "رجوع",
                    icon=ft.Icons.ARROW_FORWARD,
                    on_click=on_back,
                    style=ft.ButtonStyle(color=TEXT),
                ),
                ft.Text(title, size=22, weight=ft.FontWeight.BOLD, color=TEXT),
                ft.Container(expand=True),
                *(extra or []),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    # ------------------------------------------------------------------
    # الشاشة الرئيسية: المكتبة
    # ------------------------------------------------------------------

    # -- توقيعات الشاشات الأخرى: ينفّذها كل صنف في وحدته --

    def _dedupe_scan(self) -> None:
        raise NotImplementedError
    def _gone_sentence(self, gone: list) -> str:
        raise NotImplementedError
    def show_library(self) -> None:
        raise NotImplementedError

    def _build_alerts(self) -> list[ft.Control]:
        raise NotImplementedError

    @staticmethod
    def _alert(
        message: str,
        *,
        bgcolor: str,
        color: str,
        icon: ft.IconData,
        action: ft.Control | None = None,
        detail: str | None = None,
    ) -> ft.Control:
        raise NotImplementedError

    def _build_header(self) -> ft.Control:
        raise NotImplementedError

    def _build_sidebar(self) -> ft.Control:
        raise NotImplementedError

    def _category_tile(
        self, category: str | None, label: str, count: int, icon: ft.IconData
    ) -> ft.Control:
        raise NotImplementedError

    def _select_category(self, category: str | None) -> None:
        raise NotImplementedError

    def _scope_label(self) -> str:
        raise NotImplementedError

    def _on_create_category(self, _event) -> None:
        raise NotImplementedError

    def _on_search(self, event: ft.Event[ft.TextField]) -> None:
        raise NotImplementedError

    def _apply_search(self) -> None:
        raise NotImplementedError

    def _on_toggle_duplicates(self, event) -> None:
        raise NotImplementedError

    def _refresh_list(self, update: bool = True) -> None:
        raise NotImplementedError

    def _append_page(self, update: bool = True) -> None:
        raise NotImplementedError

    def _sync_list_area(self) -> None:
        raise NotImplementedError

    def _footer(self) -> ft.Control:
        raise NotImplementedError

    def _load_more(self) -> None:
        raise NotImplementedError

    def _on_grid_scroll(self, event) -> None:
        raise NotImplementedError

    def _empty_state(self) -> ft.Control:
        raise NotImplementedError

    def _card(self, entry: Entry) -> ft.Control:
        raise NotImplementedError

    def _entry_for_thumb(self, rel_path: str) -> Entry | None:
        raise NotImplementedError

    def _on_thumb_ready(self, entry: Entry) -> None:
        raise NotImplementedError

    def _on_refresh(self, _event) -> None:
        raise NotImplementedError

    def show_detail(self, entry: Entry) -> None:
        raise NotImplementedError

    def _rename_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def _delete_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def _move_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def _duplicate_chip(self, other: Entry) -> ft.Control:
        raise NotImplementedError

    def _open_link_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def show_add_form(
        self, source: Path, date: datetime, date_source: str
    ) -> None:
        raise NotImplementedError

    def _undo_trash(self, entry: Entry) -> None:
        raise NotImplementedError

    def _trash_dialog(self) -> None:
        raise NotImplementedError

    def _restore_from_trash_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def _purge_from_trash_dialog(self, entry: Entry) -> None:
        raise NotImplementedError

    def show_crop(
        self,
        entry: Entry,
        return_to_detail: bool,
        flash: str | None = None,
        keep_view: bool = False,
    ) -> None:
        raise NotImplementedError

    def _crop_pan_start(self, event: ft.DragStartEvent) -> None:
        raise NotImplementedError

    def _crop_pan_update(self, event: ft.DragUpdateEvent) -> None:
        raise NotImplementedError

    def _select_all(self, _event) -> None:
        raise NotImplementedError

    def _select_square(self, _event) -> None:
        raise NotImplementedError
