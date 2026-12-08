"""فهرس البلاطات: أي صورة في المكتبة تحتوي هذه المنطقة من الشاشة؟

المنطقة المقتطعة قد تكون الصورة كاملة أو نصفها أو ربعها، ولا نعرف أيها.
لذلك تُوصَف كل صورة على أربعة مستويات: بلاطة تساوي الصورة كلها (موضع واحد)،
نصفها (3x3 مواضع)، ثلثها (5x5)، ربعها (7x7) - 84 بلاطة، 8 بايت لكل بلاطة
(dHash 64 بت). البلاطة تتحرك نصف عرضها في كل خطوة، فتُصيب المنطقة أينما وقعت.

dHash وحده يقبل ما لا يشبه: لونان متقاربان يعطيان البصمة نفسها. لذلك كل
مرشّح يُتحقق منه بارتباط بيرسون على مستطيل البلاطة في المصغرة، ولا يُعرض إلا
بما فوق 0.85. والنتيجة تحمل نسبة الصورة التي طابقت، لأن أصغر ما يمكن البحث
به ربع الصورة.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from PIL import Image, ImageOps

# نسبة ضلع البلاطة إلى ضلع الصورة. الأربعة معاً تعطي 84 موضعاً.
LEVELS = (1.0, 0.5, 1.0 / 3.0, 0.25)
TILES_PER_PHOTO = 84
HASH_BYTES = 8
MASK64 = (1 << 64) - 1
SIGN64 = 1 << 63
MATCH_BITS = 12
# أبعد مسافة بصمة يُحتمل أن تكون تطابقاً حقيقياً. قِيست على هذا الفهرس: صورة
# سُحبت كاملة أو مقصوصة نصفاً أو ربعاً أو مصغّرة إلى 0.25 أو معاد ضغطها أو
# مدوّرة 1.5 درجة أو مغبّشة بقيت مسافتها 4 بتات أو أقل. والحد هنا 12، أي
# عتبة الترشيح نفسها: ضيّقه أكثر كان سيُسقط تطابقاً حقيقياً بمسافة 12 في
# اختبارنا، وهو ما لا يجوز. التوفير يأتي من قراءة المصغرة لا من إسقاط مرشح.
VERIFY_GAP = MATCH_BITS
# أقل نسبة من مستطيل البلاطة يجب أن تقع داخل الصورة المقروءة ليُقبل التحقق
# عليها. المصغرة الافتراضية مربع من منتصف الصورة، فبلاطة الصورة كاملة تغطي
# ثلثيها ويُقبل التحقق عليها؛ وبلاطة في طرفها تغطي أقل من ذلك فيُقرأ الأصل.
VERIFY_MIN_COVER = 0.35
# أكبر عدد صور يُشتغل عليها في الدفعة الواحدة. البحث يمرّ على المرشحين دفعةً
# بعد دفعة، فيبقى ما هو مشتغل عليه محدوداً، ويُقال للمستخدم أين وصل، ويُقطع
# في أي لحظة دون أن يضيع ما تأكّد.
VERIFY_BATCH = 100
# أقصر مدة بين تقريرين أثناء التحقق: الشريط يتحرك، والشاشة لا تُغرق بتحديث.
REPORT_SECONDS = 0.3
VERIFY_R = 0.85
# فرقٌ في الارتباط لا يستحقّ تفضيل الجزء على الكلّ
TIE_MARGIN = 0.03
VERIFY_SIZE = 32
# أصغر ضلع لمستطيل البلاطة يُقبل التحقق عنده من مصغّرة: ضعف مقاس المقارنة.
VERIFY_MIN_PIXELS = 64
# المقاس الذي يُفكّ إليه الأصل للتحقق: ربع الصورة فيه 160 بكسل، وهو أكثر
# مما تحتاجه مقارنة 32×32، وفكّ 640 أسرع من فكّ 1280 بأكثر من النصف.
VERIFY_SOURCE = 640
# تطابق واثق على الصورة كاملة: لا شيء بعده يزيد الحصة، فيكفي لوقف المسح.
CONFIDENT_R = 0.97
# أصغر نسبة من الصورة يمكن أن تُطابق: مستوى الربع، ناقص هامش التحقق.
SMALLEST_SHARE = LEVELS[-1]
# نسخة الوصف: تتغيّر إذا تغيّر من أين تُحسب البلاطات أو كيف. بلاطات محسوبة
# بوصف قديم تُنتج مستويات خاطئة بصمت (قيس: بلاطات من مصغرة مربعة جعلت سحباً
# كاملاً يُعلن النصف)، فتُمسح مرة واحدة عند اختلاف النسخة.
TILE_VERSION = 2
# أقصى ضلع للصورة التي تُحسب منها البلاطات: أكبر من المصغرة الكاملة، وأصغر
# من أن يكلّف فكّ ترميز صورة كاملة لكل صورة في المكتبة.
FIT_SOURCE = 640

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tiles (
    rel_path TEXT NOT NULL,
    level    INTEGER NOT NULL,
    pos      INTEGER NOT NULL,
    hash     INTEGER NOT NULL,
    PRIMARY KEY (rel_path, level, pos)
);
CREATE INDEX IF NOT EXISTS tiles_level ON tiles(level, hash);
CREATE TABLE IF NOT EXISTS tile_version (
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tile_index_state (
    rel_path TEXT PRIMARY KEY,
    mtime    REAL NOT NULL,
    at       TEXT NOT NULL
);
"""


def _header_size(path: Path) -> tuple[int, int] | None:
    """مقاس الصورة من رأس الملف وحده، بلا فكّ: سؤال رخيص قبل الدفع."""
    if not path.exists():
        return None
    try:
        with Image.open(path) as opened:
            return opened.size
    except OSError:
        return None


def _part_of(
    region: Image.Image,
    left: float,
    top: float,
    span_x: float,
    span_y: float,
    inside: tuple[float, float, float, float],
) -> Image.Image:
    """الجزء المقابل من الاستعلام لما ظهر من البلاطة في الصورة المقروءة.

    الاستعلام هو البلاطة نفسها، فما ظهر منها يُقصّ بالنسب نفسها لا بالتخمين.
    """
    width, height = region.size
    fx0 = (inside[0] - left) / span_x
    fy0 = (inside[1] - top) / span_y
    fx1 = (inside[2] - left) / span_x
    fy1 = (inside[3] - top) / span_y
    return region.crop(
        (
            round(fx0 * width),
            round(fy0 * height),
            round(fx1 * width),
            round(fy1 * height),
        )
    )


def _turned_by_exif(path: Path) -> bool:
    """هل تحتاج الصورة إدارة من EXIF؟ المصغرات تُدار، والفهرس لا يدير."""
    try:
        with Image.open(path) as opened:
            orientation = opened.getexif().get(274, 1)
    except OSError:
        return False
    return orientation not in (None, 1)


def _box_in_frame(
    box: tuple[float, float, float, float],
    original: tuple[int, int],
    offset: tuple[float, float, float],
    scale: float,
) -> tuple[float, float, float, float]:
    """مستطيل بنسب الأصل ← بكسل في الصورة المصغّرة (أو المفكوكة).

    ``offset`` هو حدّ القصّة في الأصل و``scale`` نسبة التصغير، فالمسار من
    بلاطة فُهرست على الأصل إلى موضعها في المصغرة معروف بالضبط، مربعةً كانت
    المصغرة أو كاملة النسبة.
    """
    left_offset, top_offset, _unused = offset
    return (
        (box[0] * original[0] - left_offset) * scale,
        (box[1] * original[1] - top_offset) * scale,
        (box[2] * original[0] - left_offset) * scale,
        (box[3] * original[1] - top_offset) * scale,
    )


def _open_rgb(path: Path, max_side: int = FIT_SOURCE) -> Image.Image | None:
    """الصورة كاملة اللون، ولفكّ JPEG يُطلب نصف المقاس قبل القراءة.

    فكّ صورة 12 ميغابكسل يستغرق 86ms، وهي أكثر ما يُنفق في التحقق: يُفكّ ملف
    كامل ليُصغَّر إلى 640. ``draft`` يجعل فاكّ JPEG يعطينا نصف المقاس من مسار
    الترميز نفسه (36ms في القياس)، والمصغّرة الناتجة هي نفسها تقريباً.
    """
    try:
        with Image.open(path) as opened:
            if opened.format == "JPEG":
                opened.draft("RGB", (max_side * 2, max_side * 2))
            return opened.convert("RGB")
    except OSError:
        return None


class SearchCancelled(Exception):
    """أُوقف البحث بطلب من المستخدم: لا نتيجة ولا خطأ، والخيط يعود فوراً."""


class RegionMatch(NamedTuple):
    """صورة طابقت المنطقة، وكم من الصورة طابق، ومدى التطابق."""

    rel_path: str
    level: int
    distance: int
    correlation: float
    share: float
    query: int = -1

    @property
    def percent(self) -> int:
        """نسبة الصورة التي غطّتها المنطقة، مقرّبة للأعلى."""
        return max(1, min(100, math.ceil(self.share * 100)))


def level_positions(fraction: float) -> int:
    """عدد المواضع في كل اتجاه لمستوى: البلاطة تخطو نصف عرضها."""
    return max(1, round(2 / fraction) - 1)


def level_boxes(fraction: float) -> list[tuple[float, float, float, float]]:
    """مستطيلات المستوى بإحداثيات نسبية (0..1): يسار، أعلى، يمين، أسفل."""
    count = level_positions(fraction)
    step = 0.0 if count == 1 else (1.0 - fraction) / (count - 1)
    boxes: list[tuple[float, float, float, float]] = []
    for row in range(count):
        for col in range(count):
            left = col * step
            top = row * step
            boxes.append((left, top, left + fraction, top + fraction))
    return boxes


def all_levels() -> list[tuple[float, list[tuple[float, float, float, float]]]]:
    return [(fraction, level_boxes(fraction)) for fraction in LEVELS]


def tile_count() -> int:
    return sum(len(boxes) for _fraction, boxes in all_levels())


def pixel_box(
    box: tuple[float, float, float, float], width: int, height: int
) -> tuple[int, int, int, int]:
    left, top, right, bottom = box
    return (
        max(0, min(width - 1, round(left * width))),
        max(0, min(height - 1, round(top * height))),
        max(1, min(width, round(right * width))),
        max(1, min(height, round(bottom * height))),
    )


def dhash(image: Image.Image) -> int:
    """بصمة 64 بت: كل بت يقارن بكسلين متجاورين في صورة 9x8 رمادية."""
    grey = ImageOps.grayscale(image).resize((9, 8), Image.Resampling.BILINEAR)
    pixels = list(grey.tobytes())
    value = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            value = (value << 1) | (1 if pixels[offset + col] < pixels[offset + col + 1] else 0)
    return value


def to_db(value: int) -> int:
    """SQLite تخزّن أعداداً موقّعة 64 بت؛ البصمة غير موقّعة، فتُزاح عند الحفظ."""
    return value - (1 << 64) if value >= SIGN64 else value


def from_db(value: int) -> int:
    return int(value) & MASK64


def distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def tile_hashes(image: Image.Image) -> list[tuple[int, int, int]]:
    """(مستوى، موضع، بصمة) لكل بلاطة في الصورة: 84 صفاً."""
    width, height = image.size
    found: list[tuple[int, int, int]] = []
    for index, (_fraction, boxes) in enumerate(all_levels()):
        for position, box in enumerate(boxes):
            piece = image.crop(pixel_box(box, width, height))
            found.append((index, position, dhash(piece)))
    return found


def pearson(left: Image.Image, right: Image.Image) -> float:
    """ارتباط بيرسون على صورتين رماديتين بنفس المقاس. -1..1."""
    a = list(ImageOps.grayscale(left).resize((VERIFY_SIZE, VERIFY_SIZE)).tobytes())
    b = list(ImageOps.grayscale(right).resize((VERIFY_SIZE, VERIFY_SIZE)).tobytes())
    count = len(a)
    mean_a = sum(a) / count
    mean_b = sum(b) / count
    covariance = 0.0
    variance_a = 0.0
    variance_b = 0.0
    for x, y in zip(a, b, strict=True):
        dx = x - mean_a
        dy = y - mean_b
        covariance += dx * dy
        variance_a += dx * dx
        variance_b += dy * dy
    if variance_a <= 0.0 or variance_b <= 0.0:
        return 0.0
    return covariance / math.sqrt(variance_a * variance_b)


def region_is_flat(image: Image.Image) -> bool:
    """منطقة لون واحد: لا شيء يُقارن، والمقارنة ستعطي كل الصور متساوية."""
    grey = ImageOps.grayscale(image).resize((VERIFY_SIZE, VERIFY_SIZE))
    values = list(grey.tobytes())
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return variance < 4.0


class TileIndex:
    """فهرس البلاطات داخل قاعدة المكتبة نفسها، بلا خدمة ولا ملف آخر."""

    def __init__(self, library) -> None:
        self.library = library
        self.conn: sqlite3.Connection = library.conn
        self._local = threading.local()
        self.source_counts = {"thumb": 0, "original": 0}
        self._source_kind = "original"
        # executescript يبدأ بـ COMMIT، فيقطع أي معاملة مفتوحة على اتصال
        # المكتبة. لا يُنفَّذ إلا إذا كان الجدول غائباً فعلاً.
        exists = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tiles'"
        ).fetchone()
        if exists is None:
            self.conn.executescript(_SCHEMA)
            self.conn.commit()
        # المسار يُقرأ مرة واحدة على خيط البناء: قراءته من خيط آخر تلمس
        # الاتصال نفسه، وهو ما يرفضه sqlite.
        self.db_path = self._detect_path()
        self._check_version()

    def _check_version(self) -> None:
        row = self.conn.execute("SELECT version FROM tile_version").fetchone()
        if row is not None and int(row[0]) == TILE_VERSION:
            return
        with self.conn:
            self.conn.execute("DELETE FROM tiles")
            self.conn.execute("DELETE FROM tile_index_state")
            self.conn.execute("DELETE FROM tile_version")
            self.conn.execute("INSERT INTO tile_version(version) VALUES(?)", (TILE_VERSION,))

    def _detect_path(self) -> str | None:
        for row in self.conn.execute("PRAGMA database_list"):
            if row[2]:
                return str(row[2])
        return None

    def _db(self) -> sqlite3.Connection:
        """اتصال خاص بالخيط الذي يقرأ.

        sqlite يرفض استخدام اتصال أُنشئ في خيط من خيط آخر، والبحث يجري في
        خيط المؤشر لا في خيط الواجهة. كل خيط يفتح اتصاله على الملف نفسه،
        والمكتبة في الذاكرة تبقى على اتصالها الوحيد.
        """
        current = getattr(self._local, "conn", None)
        if current is None:
            path = self.db_path
            current = self.conn if path is None else sqlite3.connect(path, check_same_thread=False)
            self._local.conn = current
        return current

    # ---- البناء -------------------------------------------------------
    def _source_image(self, rel_path: str) -> Image.Image | None:
        """صورة تُقاس عليها البلاطات، بنسبة الصورة نفسها لا مقصوصة.

        الأصل أولاً مصغّراً: هو النسبة الحقيقية دائماً. ثم المصغرة الكاملة،
        وأخيراً المربعة: المربعة تقصّ الجوانب فتزحزح كل بلاطة عن موضعها
        الحقيقي، فلا تُستعمل إلا إذا لم يبق غيرها.
        """
        original = self.library.data_dir / rel_path
        if original.exists():
            loaded = _open_rgb(original)
            if loaded is not None:
                loaded.thumbnail((FIT_SOURCE, FIT_SOURCE))
                return loaded
        fit = self.library.fit_thumbnail_path_for(rel_path)
        if fit.exists():
            loaded = _open_rgb(fit)
            if loaded is not None:
                self.source_counts["thumb"] += 1
                return loaded
        square = self.library.thumbnail_path_for(rel_path)
        if square.exists():
            return _open_rgb(square)
        return None

    def _crop_of(self, rel_path: str) -> tuple[float, float, float, float] | None:
        """حدود القصّ المحفوظة للصورة بالبكسل في الأصل، أو None إن لم تُقصّ."""
        row = (
            self._db()
            .execute("SELECT crop FROM items WHERE rel_path = ?", (rel_path,))
            .fetchone()
        )
        if not row or not row[0]:
            return None
        try:
            values = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        if not isinstance(values, list) or len(values) != 4:
            return None
        left, top, right, bottom = (float(value) for value in values)
        if right - left < 1 or bottom - top < 1:
            return None
        return (left, top, right, bottom)

    def _verify_frame(
        self, rel_path: str, size: tuple[int, int]
    ) -> tuple[tuple[float, float, float], float, tuple[int, int]] | None:
        """حدّ القصّة ونسبة التصغير والمقاس الأصلي لهذه المصغرة.

        المصغرة تُصنع من قصّة الصورة المحفوظة (``crop``)، وإن لم تكن محفوظة
        فالمصنع يقصّ مربعاً من منتصفها (``ensure_thumbnail``) أو يأخذ الصورة
        كاملة (``ensure_fit_thumbnail``). الأشكال الثلاثة معروفة هنا، فالمسار
        من بكسل الأصل إلى المصغرة محسوب لا مخمَّن.
        """
        original = _header_size(self.library.data_dir / rel_path)
        if original is None or not original[0] or not original[1]:
            return None
        width, height = size
        if width <= 0 or height <= 0:
            return None
        if _turned_by_exif(self.library.data_dir / rel_path):
            # المصغرة تُدار بـEXIF والفهرس يقرأ الأصل كما هو: التحقق عليها
            # يقارن صورة مقلوبة، فلا تُستعمل.
            return None
        crop = self._crop_of(rel_path)
        if crop is not None:
            left, top, right, bottom = crop
            if right - left < 1 or bottom - top < 1:
                return None
            scale = width / (right - left)
            if abs(scale - height / (bottom - top)) > 0.02 * scale:
                return None
            return ((left, top, 1.0), scale, original)
        aspect = original[0] / original[1]
        if abs(width / height - aspect) <= 0.02 * aspect:
            return ((0.0, 0.0, 1.0), width / original[0], original)
        if abs(width - height) <= 2:
            side = min(original[0], original[1])
            left = (original[0] - side) // 2
            top = (original[1] - side) // 2
            return ((float(left), float(top), 1.0), width / side, original)
        return None

    def _verify_source(
        self,
        rel_path: str,
        hits: list[tuple[int, int, int, int]],
        *,
        originals: bool = False,
    ) -> Any:
        """أصغر صورة تكفي للتحقق، ومعها تحويل بكسلاتها إلى بكسل الأصل.

        المصغرة المخزّنة تُقرأ قبل الأصل (40 كيلوبايت لا 4 ميغابايت)، مربعةً
        كانت أو كاملة، ما دام مستطيل البلاطة فيها 64 بكسل أو أكثر. وإلا يُفتح
        الأصل بفكّ 640 بدل 1280.
        """
        fit = self.library.fit_thumbnail_path_for(rel_path)
        square = self.library.thumbnail_path_for(rel_path)
        # إعداد «التحقق من الأصل»: يفتح الأصل دائماً، أبطأ وأدقّ، ومغلق افتراضياً
        for path in (() if originals else (fit, square)):
            size = _header_size(path)
            if size is None:
                continue
            frame = self._verify_frame(rel_path, size)
            if frame is None:
                continue
            offset, scale, original = frame
            loaded = _open_rgb(path)
            if loaded is not None:
                self.source_counts["thumb"] += 1
                self._source_kind = "thumb"
                return (loaded, offset, scale, original)
        original_path = self.library.data_dir / rel_path
        size = _header_size(original_path)
        loaded = _open_rgb(original_path, max_side=VERIFY_SOURCE)
        if loaded is not None and size is not None:
            self.source_counts["original"] += 1
            self._source_kind = "original"
            return (loaded, (0.0, 0.0, 1.0), 1.0, size)
        source = self._source_image(rel_path)
        if source is None:
            return None
        self._source_kind = "original"
        return (source, (0.0, 0.0, 1.0), 1.0, source.size)

    def _mtime_of(self, rel_path: str) -> float:
        row = (
            self._db().execute("SELECT mtime FROM items WHERE rel_path = ?", (rel_path,)).fetchone()
        )
        return float(row[0]) if row and row[0] is not None else 0.0

    def indexed(self, rel_path: str) -> bool:
        row = (
            self._db()
            .execute("SELECT mtime FROM tile_index_state WHERE rel_path = ?", (rel_path,))
            .fetchone()
        )
        return bool(row) and abs(float(row[0]) - self._mtime_of(rel_path)) < 1e-6

    def pending(self, limit: int | None = None) -> list[str]:
        sql = (
            "SELECT i.rel_path FROM items i"
            " LEFT JOIN tile_index_state s ON s.rel_path = i.rel_path"
            " WHERE i.status = 'ok' AND (s.rel_path IS NULL OR s.mtime <> i.mtime)"
            " ORDER BY i.rel_path"
        )
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [row[0] for row in self._db().execute(sql)]

    def index_one(self, rel_path: str) -> bool:
        image = self._source_image(rel_path)
        if image is None:
            return False
        hashes = tile_hashes(image)
        stamp = datetime.now().isoformat(timespec="seconds")
        db = self._db()
        with db:
            db.execute("DELETE FROM tiles WHERE rel_path = ?", (rel_path,))
            db.executemany(
                "INSERT INTO tiles(rel_path, level, pos, hash) VALUES(?, ?, ?, ?)",
                [(rel_path, level, pos, to_db(value)) for level, pos, value in hashes],
            )
            db.execute(
                "INSERT INTO tile_index_state(rel_path, mtime, at) VALUES(?, ?, ?)"
                " ON CONFLICT(rel_path) DO UPDATE SET mtime = excluded.mtime, at = excluded.at",
                (rel_path, self._mtime_of(rel_path), stamp),
            )
        return True

    def index_all(self, limit: int | None = None, progress=None) -> tuple[int, int]:
        """يفهرس المعلّق كله. يعيد (عدد المفهرس، عدد المتبقي)."""
        done = 0
        for rel_path in self.pending(limit):
            if self.index_one(rel_path):
                done += 1
            if progress is not None:
                progress(done)
        return done, len(self.pending())

    def count(self) -> int:
        return int(self._db().execute("SELECT count(*) FROM tiles").fetchone()[0])

    def photos(self) -> int:
        """عدد الصور المفهرسة، من أي خيط: الاتصال يُفتح للخيط الذي يسأل."""
        return int(self._db().execute("SELECT count(DISTINCT rel_path) FROM tiles").fetchone()[0])

    # ---- البحث --------------------------------------------------------
    def search(
        self,
        region: Image.Image,
        *,
        bits: int = MATCH_BITS,
        verify_r: float = VERIFY_R,
        limit: int = 24,
    ) -> list[RegionMatch]:
        """الصور التي تحتوي المنطقة، الأقرب أولاً."""
        return self.search_many([region], bits=bits, verify_r=verify_r, limit=limit)

    def search_many(
        self,
        regions: list[Image.Image],
        *,
        bits: int = MATCH_BITS,
        verify_r: float = VERIFY_R,
        limit: int = 24,
        verify_gap: int = VERIFY_GAP,
        verify_batch: int = VERIFY_BATCH,
        originals: bool = False,
        progress: Callable[[str, int, int], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        stats: dict[str, Any] | None = None,
    ) -> list[RegionMatch]:
        """عدة استعلامات في مسحة واحدة: السحب يُقارن بعدة مقاسات معاً.

        المسح يقرأ البلاطات كلها لأن Hamming لا يُفهرَس في SQLite؛ لذلك
        الاستعلامات تُقارن في المرور نفسه بدل مسحة لكل مقاس.

        ``progress`` يقول ما يجري بالعدد (مسح، ثم تحقق) و``should_stop`` يُقطع
        به البحث في أي لحظة، و``stats`` يحمل التفصيل الذي يُكتب في السجل: كم
        صفاً قُرئ، وكم مرشحاً قُورن، وثواني كل مرحلة.
        """
        queries = [dhash(region) for region in regions]
        self.source_counts = {"thumb": 0, "original": 0}
        self._source_kind = "original"
        rows_total = self.count()
        best: dict[str, dict[int, tuple[int, int, int, int]]] = {}
        scan_started = time.monotonic()
        seen = 0
        cursor = self._db().execute("SELECT level, pos, hash, rel_path FROM tiles")
        for level, pos, value, rel_path in cursor:
            seen += 1
            if should_stop is not None and seen % 512 == 0 and should_stop():
                raise SearchCancelled
            stored = from_db(int(value))
            for index, query in enumerate(queries):
                gap = distance(query, stored)
                if gap > bits:
                    continue
                found = best.setdefault(rel_path, {})
                current = found.get(index)
                if current is None or gap < current[0]:
                    found[index] = (gap, level, pos, index)
            if progress is not None and seen % 2048 == 0:
                progress("scan", seen, rows_total)
        scan_seconds = time.monotonic() - scan_started
        if progress is not None:
            progress("scan", rows_total, rows_total)
        verify_started = time.monotonic()
        matches: list[RegionMatch] = []
        verified = 0
        skipped = 0
        done = 0
        stopped = False
        confident = False
        reached_limit = False
        total = 0
        candidates = 0
        # كل صورة في المكتبة تُقارن، لا سقف يُسقط صورة من البحث: صورة حقيقية
        # ترتيبها بعد المئة في الفهرسة كانت لا تُفتح أبداً. الترتيب بالأقرب
        # بصمةً أولاً، وما ليس له بصمة قريبة يُقارن بعدها، والتوقف عند تطابق
        # واثق على الصورة كاملة أو عند بلوغ عدد النتائج المطلوب.
        photos = [
            str(row[0]) for row in self._db().execute("SELECT DISTINCT rel_path FROM tiles")
        ]
        if photos:
            gaps = {rel_path: min(hits.values())[0] for rel_path, hits in best.items()}
            ordered = sorted(photos, key=lambda rel_path: (gaps.get(rel_path, 1 << 30), rel_path))
            total = len(ordered)
            candidates = len(gaps)
            start = 0
            last_report = verify_started
            while start < total and not (stopped or confident or reached_limit):
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                batch = ordered[start : start + max(1, verify_batch)]
                for rel_path in batch:
                    if should_stop is not None and should_stop():
                        stopped = True
                        break
                    done += 1
                    if gaps.get(rel_path, 1 << 30) > verify_gap:
                        # مرتبة بالمسافة: كل ما بعده أبعد، فلا يُفتح منه شيء
                        skipped = total - done + 1
                        start = total
                        break
                    hits = sorted(best.get(rel_path, {}).values())
                    checked = (
                        self._verify(regions, rel_path, hits, originals=originals)
                        if hits
                        else None
                    )
                    if hits:
                        verified += 1
                    if checked is not None:
                        matches.append(checked)
                        if (
                            checked.share >= 0.999
                            and checked.correlation >= CONFIDENT_R
                        ):
                            confident = True
                            break
                        if len(matches) >= limit:
                            reached_limit = True
                            break
                    now = time.monotonic()
                    if progress is not None and now - last_report >= REPORT_SECONDS:
                        last_report = now
                        progress("verify", done, total)
                start += len(batch)
                if progress is not None and not (confident or reached_limit):
                    last_report = time.monotonic()
                    progress("verify", done, total)
        if stats is not None:
            stats.update(
                rows=seen,
                queries=len(queries),
                candidates=candidates,
                photos=total,
                verified=verified,
                checked=verified,
                done=done,
                skipped=skipped,
                stopped=stopped,
                batch=max(1, verify_batch),
                originals=originals,
                thumb_opens=self.source_counts["thumb"],
                original_opens=self.source_counts["original"],
                scan_seconds=scan_seconds,
                verify_seconds=time.monotonic() - verify_started,
            )
        # ارتباطٌ أعلى لجزء لا يعني اختياراً أدقّ: بلاطة النصف تطابق نصف الصورة
        # بارتباط أعلى قليلاً من مطابقة الصورة كلها، فيُعلن النصف فائزاً لسحبٍ
        # يطابق الصورة كلها، ويقول «50%» لمن سحب الصورة كاملة. بين المتقاربين
        # في الارتباط، الأكبر حصةً يفوز: هو ما يصف ما اختاره المستخدم.
        if matches:
            best_r = max(match.correlation for match in matches)
            matches.sort(
                key=lambda match: (
                    match.correlation < best_r - TIE_MARGIN,
                    -match.share,
                    -match.correlation,
                )
            )
        return matches

    def _verify(
        self,
        regions: list[Image.Image],
        rel_path: str,
        hits: list[tuple[int, int, int, int]],
        *,
        verify_r: float = VERIFY_R,
        originals: bool = False,
    ) -> RegionMatch | None:
        """أفضل ارتباط بين أي استعلام وأي مستطيل بلاطة في هذه الصورة.

        المصغرة تُقرأ أولاً لأنها أرخص بمرات. فإن لم تُظهر ما يكفي لأن البلاطة
        تقع خارج قصّها، يُقرأ الأصل مرة واحدة بدلها بدل أن تُعلن الصورة خالية.
        """
        source = self._verify_source(rel_path, hits, originals=originals)
        if source is None:
            return None
        checked, short = self._best_against(regions, rel_path, hits, source, verify_r)
        if checked is not None or not short or self._source_kind != "thumb":
            return checked
        original_path = self.library.data_dir / rel_path
        size = _header_size(original_path)
        loaded = _open_rgb(original_path, max_side=VERIFY_SOURCE)
        if loaded is None or size is None:
            return None
        self.source_counts["original"] += 1
        checked, _short = self._best_against(
            regions, rel_path, hits, (loaded, (0.0, 0.0, 1.0), 1.0, size), verify_r
        )
        return checked

    def _best_against(
        self,
        regions: list[Image.Image],
        rel_path: str,
        hits: list[tuple[int, int, int, int]],
        source: Any,
        verify_r: float,
    ) -> tuple[RegionMatch | None, bool]:
        """أفضل تطابق في صورة واحدة، وهل بقي جزء من البلاطات خارج ما قُرئ."""
        image, offset, scale, original = source
        short = False
        width, height = image.size
        levels = all_levels()
        candidates: list[RegionMatch] = []
        for gap, level, pos, which in hits:
            if level >= len(levels) or pos >= len(levels[level][1]) or which >= len(regions):
                continue
            left, top, right, bottom = _box_in_frame(
                levels[level][1][pos], original, offset, scale
            )
            span_x = right - left
            span_y = bottom - top
            if span_x < 2 or span_y < 2:
                continue
            inside = (
                max(0.0, left),
                max(0.0, top),
                min(float(width), right),
                min(float(height), bottom),
            )
            covered = (inside[2] - inside[0]) * (inside[3] - inside[1])
            if covered < VERIFY_MIN_COVER * span_x * span_y:
                short = True
                continue
            box = (
                round(inside[0]),
                round(inside[1]),
                round(inside[2]),
                round(inside[3]),
            )
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                continue
            part = _part_of(regions[which], left, top, span_x, span_y, inside)
            correlation = pearson(part, image.crop(box))
            if correlation < verify_r:
                continue
            candidates.append(
                RegionMatch(
                    rel_path=rel_path,
                    level=level,
                    distance=gap,
                    correlation=correlation,
                    share=LEVELS[level],
                    query=which,
                )
            )
        if not candidates:
            return (None, short)
        best_r = max(candidate.correlation for candidate in candidates)
        near = [c for c in candidates if c.correlation >= best_r - TIE_MARGIN]
        return (max(near, key=lambda c: (c.share, c.correlation)), short)

    def forget(self, rel_paths: Iterable[str]) -> None:
        with self.conn:
            for rel_path in rel_paths:
                self.conn.execute("DELETE FROM tiles WHERE rel_path = ?", (rel_path,))
                self.conn.execute("DELETE FROM tile_index_state WHERE rel_path = ?", (rel_path,))


def measure_device(index: TileIndex, photos: int = 20) -> dict[str, float]:
    """يقيس على صور المستخدم نفسها ما يتنبأ بزمن البحث فعلاً.

    ثلاثة أرقام، كلها من عمل حقيقي لا من درجة مصطنعة: زمن فتح مصغرة مخزّنة،
    وزمن فتح أصل بالمقاس الذي يفكّ به التحقق، وسرعة مقارنة البصمات في الثانية.
    الصور موزّعة على المكتبة (كل واحدة من كل خطوة) لا أول عشرين أبجدياً.
    """
    db = index._db()
    paths = [
        str(row[0]) for row in db.execute("SELECT DISTINCT rel_path FROM tiles ORDER BY rel_path")
    ]
    thumb_times: list[float] = []
    original_times: list[float] = []
    if paths:
        step = max(1, len(paths) // max(1, photos))
        for rel_path in paths[::step][:photos]:
            for path, bucket in (
                (index.library.thumbnail_path_for(rel_path), thumb_times),
                (index.library.data_dir / rel_path, original_times),
            ):
                # نانوثانية لا ثانية: ساعة ويندوز قد تكون خشنة (نحو 15.6 مللي)،
                # فقياس بالميلي ثانية أعطى صفراً على مُشغّل ويندوز، أي رقماً كاذباً.
                started = time.perf_counter_ns()
                image = _open_rgb(path, max_side=VERIFY_SOURCE)
                if image is not None:
                    bucket.append((time.perf_counter_ns() - started) / 1_000_000.0)
    rows = [int(row[0]) for row in db.execute("SELECT hash FROM tiles LIMIT 20000")]
    rate = 0.0
    if rows:
        query = dhash(Image.new("RGB", (64, 64), (90, 40, 20)))
        started = time.perf_counter_ns()
        for value in rows:
            distance(query, from_db(value))
        passed = (time.perf_counter_ns() - started) / 1_000_000_000.0
        rate = len(rows) / passed if passed > 0 else 0.0
    return {
        "photos": float(min(len(thumb_times), len(original_times))),
        "thumb_ms": _median(thumb_times),
        "original_ms": _median(original_times),
        "rows_per_second": rate,
    }


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0
