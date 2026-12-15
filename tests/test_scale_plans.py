"""حراسة الحجم: المسارات الساخنة لا تمسح الجدول، وعدد الاستعلامات محدود.

الزمن يتغيّر بتغيّر الجهاز، وخطة الاستعلام لا: مسح كامل عاد إلى الشريط الجانبي
أو إلى التحذيرات يظهر هنا كفشل، لا كرقم أبطأ في قياس عابر.
"""

from __future__ import annotations

import pytest

from core import Library

COLUMNS = (
    "rel_path, folder, name, date, thumb, card, crop, rotate, angle,"
    " content_hash, trash_path, size, mtime, status, added_at, updated_at"
)
ROWS = 20000


@pytest.fixture(scope="module")
def library(tmp_path_factory) -> Library:
    root = tmp_path_factory.mktemp("scale")
    opened = Library(root=root, scan_now=False)
    stamp = "2026-01-01 00:00:00"
    rows = []
    for index in range(ROWS):
        folder = f"c{index % 40}"
        rows.append(
            (
                f"{folder}/{index:06d}.jpg",
                folder,
                f"{index:06d}.jpg",
                f"2026-01-{index % 28 + 1:02d} 03:04:05",
                None,
                None,
                None,
                0,
                0.0,
                None,
                None,
                0,
                0.0,
                "ok",
                stamp,
                stamp,
            )
        )
    opened.conn.executemany(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})", rows
    )
    opened.conn.commit()
    yield opened
    opened.close()


def captured(library: Library, run) -> list[str]:
    """جمل SQL التي نفّذها الإجراء فعلاً، لا التي نوى الكود تنفيذها."""
    seen: list[str] = []
    library.conn.set_trace_callback(seen.append)
    try:
        run()
    finally:
        library.conn.set_trace_callback(None)
    return [sql for sql in seen if sql.lstrip().upper().startswith("SELECT")]


def plans(library: Library, sql: str) -> list[str]:
    return [row[-1] for row in library.conn.execute("EXPLAIN QUERY PLAN " + sql)]


def scans_items(detail: str) -> bool:
    """هل هذه الخطوة مسح كامل لجدول items؟ (items_fts جدول آخر، ويُقرأ كاملاً بطبيعته)."""
    parts = detail.split()
    return len(parts) >= 2 and parts[0] == "SCAN" and parts[1] == "items"


def assert_no_table_scan(library: Library, sql: str) -> None:
    details = plans(library, sql)
    assert not any(scans_items(detail) for detail in details), (
        f"مسح كامل للجدول في: {sql}\n" + "\n".join(details)
    )


def test_alerts_and_sidebar_counts_read_indexes(library: Library) -> None:
    """عدّادات الشاشة الأولى: مسحان على الفهارس لا على الجدول."""
    for run in (
        library.summary_counts,
        library.category_counts,
        library.categories,
        lambda: library.summary_counts()["pending"],
        lambda: library.count("ok"),
        lambda: library.count("missing"),
        lambda: library.count("trashed"),
    ):
        statements = captured(library, run)
        assert statements, "الإجراء لم ينفّذ أي استعلام"
        for sql in statements:
            assert_no_table_scan(library, sql)


def test_page_queries_read_indexes(library: Library) -> None:
    """الصفحة الأولى وصفحة عميقة: من الفهرس، والترتيب في الذاكرة عند الحاجة."""
    for run in (
        lambda: library.page_with_total(0, 120),
        lambda: library.page_with_total(5000, 120),
        lambda: library.filtered_paths(None, "00012"),
    ):
        for sql in captured(library, run):
            assert_no_table_scan(library, sql)


def test_sidebar_and_alerts_cost_a_bounded_number_of_statements(library: Library) -> None:
    """العدّادات لم تعد ثلاثة استعلامات منفصلة تُكرَّر في كل رسم."""
    assert len(captured(library, library.summary_counts)) == 1
    assert len(captured(library, library.category_counts)) == 1
    assert len(captured(library, library.categories)) == 1
    assert len(captured(library, lambda: library.page_with_total(0, 120))) == 2


def test_search_pages_do_not_rescan(library: Library) -> None:
    """صفحة تالية في نفس البحث: قراءة بالمفتاح فقط."""
    query = "2026-01-0"  # يطابق آلاف الصور: صفحة ثانية حقيقية
    assert library.page_with_total(0, 120, None, query)[1] > 240
    statements = captured(library, lambda: library.page_with_total(120, 120, None, query))
    assert len(statements) == 1
    assert_no_table_scan(library, statements[0])

def test_search_index_serves_only_queries_of_three_characters_or_more(
    library: Library,
) -> None:
    """خطة البحث: كل كلمة ثلاثة محارف أو أكثر تُقرأ من الفهرس، وما دونها من الجدول.

    الـtrigram لا يخدم كلمة أقصر من ثلاثة محارف، فالاستعلام الذي يحتوي واحدة
    يبقى كله على المسار القديم؛ هذا هو الحد الذي رُفض دونه الخلط بين المسارين
    بعد قياسه (237 مللي ثانية مقابل 167).
    """
    assert library.ensure_search_index() == ROWS
    for query in ("00012", "c1/000", "2026-01-02"):
        statements = captured(library, lambda query=query: library.filtered_paths(None, query))
        assert statements, query
        details = plans(library, statements[0])
        assert any("items_fts" in detail for detail in details), (query, details)
        assert_no_table_scan(library, statements[0])
    # كلمة من محرفين، أو استعلام يجمع طويلة بقصيرة: المسار القديم كله.
    for query in ("00", "9", "12 345"):
        statements = captured(library, lambda query=query: library.filtered_paths(None, query))
        assert statements, query
        assert not any("items_fts" in sql for sql in statements), (query, statements)
