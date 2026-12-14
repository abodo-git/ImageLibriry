"""قاعدة: لكل صورة بصمة لونية واحدة تُحسب مرة وتُخزَّن، ومسافة تُفرّق بين
نسخة معاد ضغطها وصورة أخرى فعلاً.

البصمة شبكة 4x4 من متوسط اللون في Lab، والمسافة جذر متوسط مربع الفرق بين
الخلايا. ما يُقاس هنا: أن الرقم يفصل الحالتين على صور حقيقية، وأن المكتبة
التي بُنيت قبل وجود العمود تُكمل نفسها مرة واحدة، وأن إعادة المسح لا تمحوها.
"""

from __future__ import annotations

import colorsys
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw

from core import (
    COLOUR_BYTES,
    COLOUR_THRESHOLD_DEFAULT,
    Library,
    colour_distance,
    colour_signature,
)

# مخطط المكتبة قبل وجود عمود البصمة: هذا ما في جهازه الآن
OLD_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE items (
    rel_path     TEXT PRIMARY KEY,
    folder       TEXT NOT NULL DEFAULT '',
    name         TEXT NOT NULL,
    date         TEXT NOT NULL,
    thumb        TEXT,
    card         TEXT,
    crop         TEXT,
    rotate       INTEGER NOT NULL DEFAULT 0,
    angle        REAL NOT NULL DEFAULT 0,
    content_hash TEXT,
    trash_path   TEXT,
    size         INTEGER NOT NULL DEFAULT 0,
    mtime        REAL NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ok',
    time_known   INTEGER NOT NULL DEFAULT 1,
    added_at     TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
"""


def painted(path: Path, colour: tuple[int, int, int], size=(320, 240)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (250, 250, 248))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, size[0] // 2, size[1]], fill=colour)
    image.save(path, quality=92)
    return path


def busy(path: Path, size=(320, 240)) -> Path:
    """صورة نصفها أحمر ونصفها أسود: لا تشبه أي شيء آخر في هذه الاختبارات."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (10, 10, 10))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, size[0] // 2, size[1]], fill=(220, 30, 20))
    image.save(path, quality=92)
    return path


def test_the_same_picture_always_gives_the_same_signature(tmp_path: Path) -> None:
    photo = painted(tmp_path / "a.jpg", (30, 90, 160))
    first = colour_signature(photo)
    second = colour_signature(photo)
    assert first is not None and len(first) == COLOUR_BYTES
    assert first == second


def test_a_recompressed_copy_stays_close_and_another_photo_does_not(
    tmp_path: Path,
) -> None:
    """المسافة تفصل الحالتين على صور حقيقية، لا على أرقام مخترعة."""
    original = painted(tmp_path / "a.jpg", (30, 90, 160))
    copy = tmp_path / "a-copy.jpg"
    with Image.open(original) as image:
        image.save(copy, quality=35)
    other = busy(tmp_path / "b.jpg")

    base = colour_signature(original)
    near = colour_distance(base, colour_signature(copy))
    far = colour_distance(base, colour_signature(other))
    assert near < COLOUR_THRESHOLD_DEFAULT, f"نسخة معاد ضغطها بَعُدت: {near:.1f}"
    assert far > COLOUR_THRESHOLD_DEFAULT, f"صورة أخرى اقتربت: {far:.1f}"
    assert far > near * 3, f"الفارق صغير: قريب {near:.1f} بعيد {far:.1f}"


def test_a_missing_signature_is_not_treated_as_a_match(tmp_path: Path) -> None:
    photo = painted(tmp_path / "a.jpg", (30, 90, 160))
    assert colour_distance(colour_signature(photo), None) == float("inf")
    assert colour_distance(None, None) == float("inf")


def test_import_stores_one_signature_per_photo(tmp_path: Path) -> None:
    """البصمة تصل مع المصغرة لا مع النسخ: مصدر واحد لكل الصفوف.

    الإضافة لا تحسب البصمة من الأصل بعد الآن: المصغرة تُصنع بعدها بقليل،
    والبصمة تُقرأ منها (colour_source_path)، فلو حُسبت هنا لخُزّنت من مصدر
    آخر يفترق 5.1 وسيطاً عن بقية المكتبة.
    """
    source = tmp_path / "incoming"
    for index, colour in enumerate([(30, 90, 160), (200, 40, 40), (60, 160, 70)]):
        painted(source / f"2026-09-0{index + 1}_101010.jpg", colour)
    (tmp_path / "lib").mkdir(parents=True, exist_ok=True)
    library = Library(root=tmp_path / "lib", scan_now=False)
    try:
        library.import_folder(source)
        rows = list(library.conn.execute("SELECT rel_path, colour FROM items"))
        assert len(rows) == 3
        for row in rows:
            assert row["colour"] is None, "حُسبت من الأصل عند الإضافة"

        assert library.fill_missing_thumbs() >= 3
        for row in rows:
            stored = library.colour_of(row["rel_path"])
            assert stored is not None, row["rel_path"]
            assert len(stored) == COLOUR_BYTES
            thumb = library.thumbnail_path_for(row["rel_path"])
            assert stored == colour_signature(thumb), row["rel_path"]
    finally:
        library.close()


def test_a_library_from_before_the_column_fills_itself_once(tmp_path: Path) -> None:
    """العمود يُضاف فارغاً، ثم تُحسب البصمات مرة واحدة لا في كل إقلاع."""
    root = tmp_path / "lib"
    data = root / "Data" / "d"
    paths = [
        painted(data / f"2026-09-0{index + 1}_101010.jpg", colour)
        for index, colour in enumerate([(30, 90, 160), (200, 40, 40), (60, 160, 70)])
    ]
    root.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "library.db") as conn:
        conn.executescript(OLD_SCHEMA)
        conn.executemany(
            "INSERT INTO items(rel_path, name, date, added_at, updated_at) "
            "VALUES(?, ?, '2026-09-01 10:10:10', '2026-09-01 10:10:10', '2026-09-01 10:10:10')",
            [(f"d/{path.name}", path.stem) for path in paths],
        )

    library = Library(root=root, scan_now=False)
    try:
        columns = {row["name"] for row in library.conn.execute("PRAGMA table_info(items)")}
        assert "colour" in columns
        assert library.colour_of("d/2026-09-01_101010.jpg") is None

        seen: list[tuple[int, int, str]] = []
        filled = library.fill_missing_colours(
            progress=lambda done, total, name: seen.append((done, total, name))
        )
        assert filled == 3
        assert seen and seen[0][1] == 3
        for path in paths:
            assert library.colour_of(f"d/{path.name}") is not None
        assert library.fill_missing_colours() == 0, "حُسبت البصمات مرتين"
    finally:
        library.close()


def test_a_rescan_does_not_throw_the_signatures_away(tmp_path: Path) -> None:
    """إعادة قراءة القرص كلها كانت تمحو البصمة لأن الصف يُكتب كاملاً."""
    root = tmp_path / "lib"
    photo = painted(root / "Data" / "d" / "2026-09-01_101010.jpg", (30, 90, 160))
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        assert library.fill_missing_colours() == 1
        before = library.colour_of("d/2026-09-01_101010.jpg")
        assert before is not None and photo.exists()
        library.rescan_from_disk()
        assert library.colour_of("d/2026-09-01_101010.jpg") == before
        # وأي كتابة لاحقة للصف نفسه تحفظ البصمة بدل أن تُفرغها
        library._insert_entry(
            "d/2026-09-01_101010.jpg",
            photo.stem,
            __import__("datetime").datetime(2026, 9, 1, 10, 10, 10),
            date_source="name",
        )
        library.conn.commit()
        assert library.colour_of("d/2026-09-01_101010.jpg") == before
    finally:
        library.close()


def test_the_backfill_leaves_missing_files_alone(tmp_path: Path) -> None:
    """ملف اختفى من القرص لا يُحسب صورة أُكملت، ولا يُسقط الدفعة."""
    root = tmp_path / "lib"
    keep = painted(root / "Data" / "d" / "2026-09-01_101010.jpg", (30, 90, 160))
    gone = painted(root / "Data" / "d" / "2026-09-02_101010.jpg", (200, 40, 40))
    library = Library(root=root, scan_now=False)
    try:
        assert keep.exists() and gone.exists()
        library.scan()
        gone.unlink()
        assert library.fill_missing_colours() == 1
        assert library.colour_of("d/2026-09-02_101010.jpg") is None
    finally:
        library.close()


def test_a_library_of_forty_finds_the_five_pairs_and_nothing_else(
    tmp_path: Path,
) -> None:
    """التحكّم المزروع: خمسة أزواج متشابهة بين أربعين صورة.

    لو كان البحث يعيد أي شيء لكل صورة لظهر ذلك هنا، ولو كان يُسقط الصور
    التي لا بصمة لها بخطأ لظهر أيضاً.
    """
    root = tmp_path / "lib"
    data = root / "Data" / "d"
    data.mkdir(parents=True, exist_ok=True)
    pairs: list[tuple[str, str]] = []
    for index in range(5):
        colour = (20 + index * 45, 90, 160 - index * 20)
        original = painted(data / f"2026-09-0{index + 1}_101010.jpg", colour)
        copy = data / f"2026-09-0{index + 1}_101011.jpg"
        with Image.open(original) as image:
            image.resize((260, 195)).save(copy, quality=55)
        pairs.append((f"d/{original.name}", f"d/{copy.name}"))
    # ثلاثون صورة مختلفة فعلاً: عشرة ألوان × ثلاث درجات إضاءة، لا نفس
    # الصورة بخط رفيع مختلف - تلك كانت ستكون متشابهة عن حق.
    singles = []
    for hue in range(10):
        for level in range(3):
            colour = tuple(
                round(channel * 255)
                for channel in colorsys.hsv_to_rgb(hue / 10, 0.85, 0.35 + level * 0.25)
            )
            singles.append(
                painted(
                    data / f"2026-10-{len(singles) + 1:02d}_090000.jpg",
                    colour,
                    size=(320, 240),
                )
            )

    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        assert library.fill_missing_colours() == 40
        # نطاق ضيّق: نفس الصورة بعد إعادة الضغط والتصغير. لا شيء آخر يدخل
        # فيه، ولا زوج من الأزواج المزروعة يخرج منه.
        strict = 3.0
        for left, right in pairs:
            found = library.similar_by_colour(left)
            assert found, f"لا نتيجة للصورة {left}"
            assert found[0][0] == right, f"{left} أقرب إلى {found[0][0]}"
            assert found[0][1] <= strict, f"{left}: المسافة {found[0][1]:.1f}"
        for path in singles:
            rel = f"d/{path.name}"
            found = library.similar_by_colour(rel)
            near = [pair for pair in found if pair[1] <= strict]
            assert near == [], (rel, near)
            # العتبة تحدّ ما يُعرض: لو عادت المكتبة كلها لكل صورة لمرّ
            # «لا شيء قريب» بينما القائمة فيها تسعة وثلاثون اسماً.
            assert all(distance <= COLOUR_THRESHOLD_DEFAULT for _member, distance in found)
            assert len(found) <= 5, (rel, len(found))

        # صورة بلا بصمة: لا نتيجة، ولا خطأ - وهذا ما يبدو عليه نصف حساب
        left, right = pairs[0]
        library.conn.execute("UPDATE items SET colour = NULL WHERE rel_path = ?", (right,))
        library.conn.commit()
        assert all(member != right for member, _distance in library.similar_by_colour(left))
        assert library.fill_missing_colours() == 1
        assert library.similar_by_colour(left)[0][0] == right
    finally:
        library.close()


def test_a_half_written_thumbnail_falls_back_to_the_original(tmp_path: Path) -> None:
    """مصغرة نصف مكتوبة لا تعني صورة بلا بصمة: الأصل هو الملف المستقر.

    ويندوز كشف هذا: العامل يكتب المصغرة بينما المرور الخلفي يقرأها، فتفشل
    القراءة وتُترك الصورة بلا بصمة أبداً. الآن تُقرأ البصمة من الأصل، وهي
    بصمة الأصل لا المصغرة، فتُقارن بما يُقرأ من الأصل نفسه.
    """
    root = tmp_path / "lib"
    photo = painted(root / "Data" / "d" / "2026-09-01_101010.jpg", (30, 90, 160))
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        rel = "d/2026-09-01_101010.jpg"
        thumb = library.thumbnail_path_for(rel)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        whole = photo.read_bytes()
        thumb.write_bytes(whole[: len(whole) // 2])
        assert colour_signature(thumb) is None, "المصغرة النصف مكتوبة تُقرأ؟"
        assert library.fill_missing_colours() == 1
        assert library.colour_of(rel) == colour_signature(photo)
        assert library.count_colour_failures() == 0
    finally:
        library.close()


def test_a_photo_that_cannot_be_read_is_recorded_with_its_reason(
    tmp_path: Path,
) -> None:
    """صورة تعذّرت من الأصل والمصغرة تُسجَّل بسببها، ولا تُسقَط بصمت.

    الصورة بلا بصمة لا تدخل «قريبة لوناً» إطلاقاً، فالسكوت عنها يعني صورة
    مفقودة من الميزة بلا كلمة تفسّر لماذا.
    """
    root = tmp_path / "lib"
    photo = painted(root / "Data" / "d" / "2026-09-02_101010.jpg", (200, 40, 40))
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        rel = "d/2026-09-02_101010.jpg"
        thumb = library.thumbnail_path_for(rel)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        photo.write_bytes(b"not a jpeg")
        thumb.write_bytes(b"not a jpeg either")
        assert library.fill_missing_colours() == 0
        assert library.colour_of(rel) is None
        assert library.count_colour_failures() == 1
        reason = library.colour_failure_map()[rel]
        assert reason.strip(), "العدد وحده لا يقول ما جرى"
    finally:
        library.close()


def test_the_reason_goes_away_when_the_photo_reads_again(tmp_path: Path) -> None:
    """سبب فشل باقٍ على صورة سليمة كذب: نجاح البصمة يمحو السبب."""
    root = tmp_path / "lib"
    photo = painted(root / "Data" / "d" / "2026-09-03_101010.jpg", (40, 160, 90))
    good = photo.read_bytes()
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        rel = "d/2026-09-03_101010.jpg"
        thumb = library.thumbnail_path_for(rel)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"not a jpeg either")
        photo.write_bytes(b"not a jpeg")
        assert library.fill_missing_colours() == 0
        assert library.count_colour_failures() == 1
        photo.write_bytes(good)
        assert library.fill_missing_colours() == 1
        assert library.count_colour_failures() == 0
    finally:
        library.close()
