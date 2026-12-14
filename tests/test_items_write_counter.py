"""عدّاد كتابة واحد على ``items``، عند SQLite لا عند مسارات النداء.

المخزن يحتاج أن يعرف «هل تغيّر الجدول؟» بلا أن يتذكّر أحد إبطاله. ومفتاح
مبني على ``updated_at`` لا يصلح: العمود بدقة الثانية، فكتابتان في الثانية
نفسها تعطيان القيمة نفسها (قيس في مسبار 13:24). وعدّاد عند SQLite نفسه يرى
كل عبارة، من أي مسار، ومن أي كود يُكتب بعد اليوم.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def make_library(root: Path) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(3):
        Image.new("RGB", (60, 40), (10, 20, 30)).save(folder / f"IMG_000{index}.jpg")
    library = Library(root=root)
    library.scan()
    return library


def test_every_kind_of_write_moves_the_counter(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        rel = "d/IMG_0001.jpg"
        start = library.write_version
        assert start > 0, "الفحص نفسه كتب ولم يتحرّك العدّاد"

        library.set_date(library.entries[rel], datetime(2015, 1, 1), True)
        after_date = library.write_version
        assert after_date > start, "تصحيح تاريخ لم يحرّك العدّاد"

        library.conn.execute(
            "UPDATE items SET thumb = 'Thumbnails/x.jpg' WHERE rel_path = ?", (rel,)
        )
        library.conn.commit()
        after_thumb = library.write_version
        assert after_thumb > after_date, "كتابة مصغرة لم تحرّك العدّاد"

        library.conn.execute("DELETE FROM items WHERE rel_path = ?", ("d/IMG_0002.jpg",))
        library.conn.commit()
        assert library.write_version > after_thumb, "حذف لم يحرّك العدّاد"
    finally:
        library.close()


def test_a_write_in_the_same_second_still_moves_the_counter(tmp_path: Path) -> None:
    """الثقب الذي أفلت من مفتاح updated_at: كتابتان في الثانية نفسها."""
    library = make_library(tmp_path)
    try:
        rel = "d/IMG_0001.jpg"
        before = library.write_version
        library.set_date(library.entries[rel], datetime(2016, 1, 1), True)
        first = library.write_version
        library.set_date(library.entries[rel], datetime(2017, 1, 1), True)
        second = library.write_version
        assert first > before and second > first, (before, first, second)
    finally:
        library.close()


def test_reading_does_not_move_the_counter(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        before = library.write_version
        library.paths_with_guessed_date()
        library.paths_without_thumbnail()
        library.entries_for_paths(library.paths_in_view())
        assert library.write_version == before, "القراءة حرّكت عدّاد الكتابة"
    finally:
        library.close()


def test_closing_a_connection_never_lowers_the_version(tmp_path: Path) -> None:
    """النسخة رتيبة: إغلاق اتصال لا ينقصها، وإلا مرّ تغيير بلا إبطال.

    مجموع الاتصالات المفتوحة وحده ينقص عند الإغلاق، وقد يستقر على قيمة سابقة
    في اللحظة التي يُغلق فيها اتصال ويُفتح آخر - فيمرّ تغيير بلا إبطال. فما
    يُغلَق يُجمَّد في عدّاد منفصل.
    """
    library = make_library(tmp_path)
    try:
        library.set_date(library.entries["d/IMG_0001.jpg"], datetime(2015, 1, 1), True)
        before = library.write_version
        assert before > 0

        # اتصال ثانٍ يكتب، ثم يُغلق: نصيبه يجب أن يبقى في النسخة
        worker = library._connect()
        worker.execute(
            "UPDATE items SET thumb = 'Thumbnails/y.jpg' WHERE rel_path = ?",
            ("d/IMG_0002.jpg",),
        )
        worker.commit()
        with_worker = library.write_version
        assert with_worker > before, "كتابة الاتصال الثاني لم تُرَ"

        # الاتصال يُغلق من مسار الخيط نفسه، وهو المسار الحقيقي في التطبيق
        library._local.conn = worker
        library.close_thread_connection()
        after_close = library.write_version
        assert after_close >= with_worker, (
            f"إغلاق اتصال أنقص النسخة: {with_worker} -> {after_close}"
        )

        # وكتابة بعد الإغلاق تُحرّكها من جديد
        library.set_date(library.entries["d/IMG_0000.jpg"], datetime(2014, 1, 1), True)
        assert library.write_version > after_close, "كتابة بعد الإغلاق لم تُرَ"
    finally:
        library.close()
