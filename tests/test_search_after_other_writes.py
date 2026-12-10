"""قاعدة: نتيجة البحث لا تُقرأ من الذاكرة بعد أن كتب خيط آخر في الفهرس.

خيط الفحص وخيط الإفراغ وخيط المصغرات يكتبون على اتصالهم الخاص، لا على اتصال
الواجهة. ``total_changes`` يعدّ كتابات اتصال واحد، فكانت البصمة لا تتحرّك،
فتُعاد الصفحة من الذاكرة بعد أن تغيّرت النتائج: صور ذهبت إلى السلة تبقى
معروضة، وصورة أضافها الفحص لا تظهر، والعدّ يقول غير ما يُعرض.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core import Library

COLUMNS = (
    "rel_path, folder, name, date, thumb, card, crop, rotate, angle,"
    " content_hash, trash_path, size, mtime, status, added_at, updated_at"
)
STAMP = "2026-01-01 00:00:00"


def add(conn: sqlite3.Connection, rel_path: str, name: str, date: str) -> None:
    """يضيف صفاً كما يفعل الفحص، فيمرّ بالمشغّلات نفسها."""
    conn.execute(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        (rel_path, "c", name, date, None, None, None, 0, 0.0, None, None, 0, 0.0,
         "ok", STAMP, STAMP),
    )


@pytest.fixture()
def library(tmp_path: Path):
    opened = Library(root=tmp_path, scan_now=False)
    add(opened.conn, "c/جبل-1.jpg", "جبل-1.jpg", "2026-01-02 03:04:05")
    opened.conn.commit()
    yield opened
    opened.close()


def test_a_photo_added_by_another_connection_appears(
    library: Library, tmp_path: Path
) -> None:
    assert library.filtered_paths(None, "جبل") == ["c/جبل-1.jpg"]
    worker = sqlite3.connect(library.db_file)
    try:
        add(worker, "c/جبل-2.jpg", "جبل-2.jpg", "2026-02-02 03:04:05")
        worker.commit()
    finally:
        worker.close()
    assert library.filtered_paths(None, "جبل") == ["c/جبل-2.jpg", "c/جبل-1.jpg"]
    page, total = library.page_with_total(0, 10, None, "جبل")
    assert [entry.rel_path for entry in page] == ["c/جبل-2.jpg", "c/جبل-1.jpg"]
    assert total == 2, "العدّ والصفحة يجب أن يقولا الشيء نفسه"


def test_a_photo_trashed_by_another_connection_leaves_the_page(
    library: Library,
) -> None:
    assert library.filtered_paths(None, "جبل") == ["c/جبل-1.jpg"]
    worker = sqlite3.connect(library.db_file)
    try:
        worker.execute(
            "UPDATE items SET status = 'trashed' WHERE rel_path = ?", ("c/جبل-1.jpg",)
        )
        worker.commit()
    finally:
        worker.close()
    assert library.filtered_paths(None, "جبل") == []
    page, total = library.page_with_total(0, 10, None, "جبل")
    assert page == [] and total == 0


def test_the_same_connection_still_invalidates(library: Library) -> None:
    """إصلاحٌ لا يُسقط الحالة الأخرى: كتابة الواجهة نفسها تُبطل الذاكرة أيضاً."""
    assert library.filtered_paths(None, "جبل") == ["c/جبل-1.jpg"]
    library.conn.execute(
        "UPDATE items SET status = 'hidden' WHERE rel_path = ?", ("c/جبل-1.jpg",)
    )
    library.conn.commit()
    assert library.filtered_paths(None, "جبل") == []
