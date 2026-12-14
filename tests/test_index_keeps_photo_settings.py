"""قاعدة: كتابة صف قائم لا تمحو تعديلات المستخدم على الصورة.

``INSERT OR REPLACE`` يحذف الصف ويكتب آخر مكانه، فتضيع معه الزاوية والدوران
والقصّ وتاريخ الإضافة. الصف القائم يحدث فعلاً - خيطان يضيفان الملف نفسه، أو
صورة مخفية تعود - ولا يجوز أن يكلّف المستخدم تعديلاته على صورة لم يلمسها.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from core import Library


def test_rewriting_a_row_keeps_rotate_angle_crop_and_the_added_date(
    tmp_path: Path,
) -> None:
    library = Library(root=tmp_path, scan_now=False)
    try:
        library._insert_entry(
            "c/صورة.jpg", "صورة.jpg", datetime(2026, 1, 2, 3, 4, 5), date_source="name"
        )
        library.conn.execute(
            "UPDATE items SET rotate = 1, angle = 2.5, crop = ?,"
            " added_at = '2026-01-01 00:00:00' WHERE rel_path = ?",
            (json.dumps([10, 20, 30, 40]), "c/صورة.jpg"),
        )
        library.conn.commit()

        library._insert_entry(
            "c/صورة.jpg",
            "اسم جديد.jpg",
            datetime(2026, 5, 5, 5, 5, 5),
            size=1234,
            date_source="name",
        )

        row = library.row("c/صورة.jpg")
        assert row is not None
        assert row["rotate"] == 1, "الدوران ضاع في إعادة الكتابة"
        assert row["angle"] == 2.5, "زاوية التسوية ضاعت"
        assert json.loads(row["crop"]) == [10, 20, 30, 40], "القص ضاع"
        assert row["added_at"] == "2026-01-01 00:00:00", "تاريخ الإضافة صار اليوم"
        # وما يصف الملف يتحدّث فعلاً
        assert row["name"] == "اسم جديد.jpg"
        assert row["size"] == 1234
    finally:
        library.close()


def test_the_search_index_sees_the_new_name_after_rewriting(tmp_path: Path) -> None:
    """المشغّل يعمل على UPDATE: اسم جديد يُبحث عنه، والقديم لا يطابق."""
    library = Library(root=tmp_path, scan_now=False)
    try:
        library._insert_entry(
            "c/صورة.jpg", "قديم.jpg", datetime(2026, 1, 2, 3, 4, 5), date_source="name"
        )
        library.conn.commit()
        library.ensure_search_index()
        assert library.filtered_paths(None, "قديم") == ["c/صورة.jpg"]

        library._insert_entry(
            "c/صورة.jpg", "بديل.jpg", datetime(2026, 1, 2, 3, 4, 5), date_source="name"
        )
        library.conn.commit()

        assert library.filtered_paths(None, "بديل") == ["c/صورة.jpg"]
        assert library.filtered_paths(None, "قديم") == []
    finally:
        library.close()
