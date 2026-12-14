"""ترقية مكتبة أُنشئت بنسخة أقدم: الأعمدة الجديدة تُضاف والصفوف تبقى.

الاختبار يبدأ من قاعدة بيانات بالمخطّط القديم - نفس المخطّط الحالي بلا عمود
``date_source`` - وفيها صور حقيقية وصفوف مكتوبة كما كان يكتبها البرنامج
القديم. ثم يُفتح الفهرس بالنسخة الجديدة: كل صفّ يبقى، والعمود الجديد يُملأ
لما يمكن إثباته فقط (تاريخ الاسم)، ويبقى NULL لما لا يُعرف مصدره.

اختبار الترقية على قاعدة جديدة يُثبت المخطّط لا الترقية.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from PIL import Image

import core
from core import Library

OLD_DATE_SOURCE_BLOCK = (
    "    -- من أين جاء التاريخ: 'name' أو 'exif' أو 'mtime'."
    " NULL في صفّ قديم لا\n"
    "    -- نعرف مصدره، فلا يُقال عنه شيء بدل أن يُدَّعى.\n"
    "    date_source  TEXT,\n"
)


def old_schema() -> str:
    assert OLD_DATE_SOURCE_BLOCK in core._SCHEMA
    return core._SCHEMA.replace(OLD_DATE_SOURCE_BLOCK, "")


def test_a_library_from_the_old_schema_keeps_its_rows_and_gains_the_column(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lib"
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    named = folder / "2026-05-01_101010.jpg"
    undated = folder / "IMG_0002.jpg"
    for path in (named, undated):
        Image.new("RGB", (120, 80), (30, 90, 160)).save(path)

    # الصفوف كما كان يكتبها البرنامج القديم: بلا العمود الجديد
    conn = sqlite3.connect(root / "library.db")
    conn.executescript(old_schema())
    for rel_path, name, date in (
        ("d/2026-05-01_101010.jpg", "صورة 2026-05-01", "2026-05-01 10:10:10"),
        ("d/IMG_0002.jpg", "IMG_0002", "2019-05-04 15:22:00"),
    ):
        conn.execute(
            "INSERT INTO items(rel_path, folder, name, date, status, time_known,"
            " added_at, updated_at)"
            " VALUES(?, ?, ?, ?, 'ok', 1, ?, ?)",
            (rel_path, "d", name, date, date, date),
        )
    conn.commit()
    conn.close()

    library = Library(root=root, scan_now=False)
    try:
        rows = {
            row["rel_path"]: row
            for row in library.conn.execute(
                "SELECT rel_path, date, date_source FROM items"
            )
        }
        assert set(rows) == {"d/2026-05-01_101010.jpg", "d/IMG_0002.jpg"}, (
            "ضاع صفّ في الترقية"
        )
        # تاريخ الاسم يمكن إثباته: يُنسب إلى الاسم
        assert rows["d/2026-05-01_101010.jpg"]["date_source"] == "name"
        # لا اسم ولا دليل: يبقى مجهولاً بدل أن يُدَّعى
        assert rows["d/IMG_0002.jpg"]["date_source"] is None

        # والمكتبة تعمل بعد الترقية: الفحص لا يضيف ولا يفقد
        assert library.count("ok") == 2
        library.scan()
        assert library.count("ok") == 2
        entry = library.entries["d/IMG_0002.jpg"]
        assert entry.date == datetime(2019, 5, 4, 15, 22)
        assert entry.date_source is None
    finally:
        library.close()


def test_a_new_photo_records_where_its_date_came_from(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 80), (30, 90, 160)).save(folder / "2026-06-07_080910.jpg")
    Image.new("RGB", (120, 80), (30, 90, 160)).save(folder / "IMG_0003.jpg")
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        named = library.row("d/2026-06-07_080910.jpg")
        undated = library.row("d/IMG_0003.jpg")
        assert named is not None and undated is not None
        assert named["date_source"] == "name"
        assert undated["date_source"] == "mtime"
    finally:
        library.close()
