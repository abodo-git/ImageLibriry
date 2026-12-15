"""فهرس البحث: نفس نتائج المسح، ويبقى صحيحاً مع الإضافة والتعديل والحذف.

الفهرس يُبنى مرة واحدة على المكتبة القائمة، ويعيش بعدها بمشغّلات على الجدول.
الخطر كله في أن ينحرف عن المسح بصمت، فما يُقاس هنا هو التساوي في النتائج،
وأن بناءً انقطع في منتصفه لا يترك مكتبة نصف مفهرسة.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from core import Library

COLUMNS = (
    "rel_path, folder, name, date, thumb, card, crop, rotate, angle,"
    " content_hash, trash_path, size, mtime, status, added_at, updated_at"
)
ROWS = [
    ("c/جبل-1.jpg", "c", "جبل-1.jpg", "2026-01-02 03:04:05"),
    ("c/جبال-2.jpg", "c", "جبال-2.jpg", "2026-02-03 04:05:06"),
    ("c/IMG_0009.JPG", "c", "IMG_0009.JPG", "2026-03-04 05:06:07"),
    ("c/صورة 9.jpg", "c", "صورة 9.jpg", "2026-03-05 06:07:08"),
    ('c/quote"d.jpg', "c", 'quote"d.jpg', "2026-04-06 07:08:09"),
]
QUERIES = (
    "",
    "جبل",
    "جب",
    "جبال",
    "صورة",
    "صورة 9",
    "9",
    "img",
    "IMG_0009",
    "2026-03",
    "zzz",
    'quote"d',
    "c/جبل",
)


def insert(library: Library, *rows: tuple[str, str, str, str]) -> None:
    """يضيف صفوفاً كما يفعل الفحص، فيمرّ بها المشغّل نفسه."""
    stamp = "2026-01-01 00:00:00"
    library.conn.executemany(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        [
            (*row, None, None, None, 0, 0.0, None, None, 0, 0.0, "ok", stamp, stamp)
            for row in rows
        ],
    )
    library.conn.commit()


@pytest.fixture()
def library(tmp_path):
    opened = Library(root=tmp_path, scan_now=False)
    insert(opened, *ROWS)
    yield opened
    opened.close()


def test_index_returns_exactly_what_the_scan_returns(library: Library) -> None:
    """نفس الصور بنفس الترتيب، قبل بناء الفهرس وبعده، لكل شكل استعلام."""
    before = {query: library.filtered_paths(None, query) for query in QUERIES}
    assert before["جبل"] == ["c/جبل-1.jpg"]
    assert before["جبال"] == ["c/جبال-2.jpg"]
    assert before["صورة"] == ["c/صورة 9.jpg"]
    assert library.ensure_search_index() == len(ROWS)
    after = {query: library.filtered_paths(None, query) for query in QUERIES}
    assert after == before


def test_building_twice_does_nothing_the_second_time(library: Library) -> None:
    """البناء يقع مرة واحدة: العلم يمنع إعادة البناء في كل إقلاع."""
    assert library.ensure_search_index() == len(ROWS)
    # العدد يعود من القيمة المرجعة، والإشعار العابر يُطلقه من نادى البناء.
    # شريط التحذيرات لا يحمل رسالة تُقرأ مرة وتُمحى بإعادة رسم.
    assert library.notices == []
    assert library.ensure_search_index() is None
    assert not library.needs_search_index


def test_index_follows_add_update_and_delete(library: Library) -> None:
    """المشغّلات تُبقي الفهرس مطابقاً للجدول، فلا نتيجة قديمة ولا صورة غائبة."""
    library.ensure_search_index()
    insert(library, ("c/فهرس-جديد.jpg", "c", "فهرس-جديد.jpg", "2026-05-01 00:00:00"))
    assert library.filtered_paths(None, "جديد") == ["c/فهرس-جديد.jpg"]

    library.conn.execute(
        "UPDATE items SET name = ? WHERE rel_path = ?",
        ("قديم-معدل.jpg", "c/فهرس-جديد.jpg"),
    )
    library.conn.commit()
    assert library.filtered_paths(None, "معدل") == ["c/فهرس-جديد.jpg"]
    # الاسم القديم لم يعد في الاسم، ولا يبدأ به مقطع من المسار: لا يطابق شيئاً
    # في الفرعين معاً (القرار 87: المطابقة على الاسم أو بادئة مقطع). وكان
    # يُطابق من الفهرس وحده، لأن الفهرس يسأل كل نصّ في المسار - وهو الفرق نفسه
    # الذي أُغلق: هذا الاختبار كان يحرس الجوابين المختلفين لا تطابق الفهرس.
    assert library.filtered_paths(None, "جديد") == []
    library._search_ready = False
    assert library.filtered_paths(None, "جديد") == [], "الفرع الاحتياطي يخالف"
    library._search_ready = True

    library.conn.execute("DELETE FROM items WHERE rel_path = ?", ("c/فهرس-جديد.jpg",))
    library.conn.commit()
    assert library.filtered_paths(None, "معدل") == []


def test_an_interrupted_build_leaves_the_library_searchable(tmp_path) -> None:
    """بناء انقطع في منتصفه: المكتبة تُفتح وتُبحث، والبناء يُعاد لا يُكمَّل."""
    opened = Library(root=tmp_path, scan_now=False)
    insert(opened, *ROWS)
    # ما يتركه انقطاع: الفهرس فارغ والعلم غير مكتوب (المعاملة كلها تراجعت).
    opened.conn.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
    opened.conn.rollback()
    opened.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        assert reopened.needs_search_index
        assert reopened.filtered_paths(None, "جبال") == ["c/جبال-2.jpg"]
        assert reopened.ensure_search_index() == len(ROWS)
        assert reopened.filtered_paths(None, "جبال") == ["c/جبال-2.jpg"]
    finally:
        reopened.close()


def test_a_library_without_the_index_still_searches(tmp_path) -> None:
    """مكتبة قديمة أو SQLite لا يدعم الفهرس: البحث يعمل بالمسار القديم."""
    opened = Library(root=tmp_path, scan_now=False)
    insert(opened, *ROWS)
    opened.conn.execute("DELETE FROM meta WHERE key = 'search_index'")
    opened.conn.commit()
    opened.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        assert reopened.filtered_paths(None, "صورة 9") == ["c/صورة 9.jpg"]
        assert reopened.ensure_search_index() == len(ROWS)
    finally:
        reopened.close()

def test_replacing_a_row_leaves_no_stale_index_entry(library: Library) -> None:
    """INSERT OR REPLACE يحذف الصف القديم، وحذفه يجب أن يشغّل مشغّل الحذف.

    قبل تفعيل المشغّلات المتسلسلة بقي في الفهرس صف ميت باسم الصف السابق؛ وهو
    لا يُظهر نتيجة خاطئة بنفسه، لكن SQLite يعيد استخدام أرقام الصفوف فيطابق
    لاحقاً صورة أخرى لا تحتوي النص.
    """
    library.ensure_search_index()
    library._insert_entry(
        "c/مستبدل.jpg", "قديم-جدا.jpg", datetime(2026, 6, 1), date_source="name"
    )
    library.conn.commit()
    assert library.filtered_paths(None, "قديم") == ["c/مستبدل.jpg"]

    library._insert_entry(
        "c/مستبدل.jpg", "بديل-تماما.jpg", datetime(2026, 6, 2), date_source="name"
    )
    library.conn.commit()
    assert library.filtered_paths(None, "بديل") == ["c/مستبدل.jpg"]
    assert library.filtered_paths(None, "قديم") == []
    assert library.conn.execute("SELECT count(*) FROM items_fts").fetchone()[0] == (
        len(ROWS) + 1
    )
