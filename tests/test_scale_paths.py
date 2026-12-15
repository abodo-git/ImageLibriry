"""مسارات الحجم: صفحة وإجماليها في استعلام واحد، وعدّادات الشاشة الأولى.

الاختبارات هنا تقيس عدد الاستعلامات لا الزمن: الزمن يتغيّر بتغيّر الجهاز، أما
"العدّ صار داخل نفس الاستعلام" فهو ما يُثبت أن مسحاً كاملاً ثانياً اختفى.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library

COLUMNS = (
    "rel_path, folder, name, date, thumb, card, crop, rotate, angle,"
    " content_hash, trash_path, size, mtime, status, added_at, updated_at"
)


@pytest.fixture
def library(tmp_path: Path):
    opened = Library(root=tmp_path, scan_now=False)
    yield opened
    opened.close()


def seed(library: Library, count: int = 600, categories: int = 3) -> None:
    """فهرس صناعي بلا ملفات صور: الحجم هو ما يُختبر، لا فك الترميز."""
    stamp = "2026-01-01 00:00:00"
    rows = []
    for index in range(count):
        folder = f"c{index % categories}"
        rows.append(
            (
                f"{folder}/{index:05d}.jpg",
                folder,
                f"{index:05d}.jpg",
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
    library.conn.executemany(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})", rows
    )
    library.conn.commit()


def statements(library: Library) -> list[str]:
    """كل جملة SQL تُنفَّذ من الآن؛ يُقرأ منها ما نُفِّذ فعلاً لا ما نوى الكود."""
    seen: list[str] = []
    library.conn.set_trace_callback(seen.append)
    return seen


def test_page_with_total_matches_separate_queries(library: Library) -> None:
    seed(library, count=300)
    for category, query, exclude in (
        (None, "0001", None),
        ("c1", "01", None),
        (None, "", ["c0/00000.jpg"]),
    ):
        page, total = library.page_with_total(0, 40, category, query, exclude)
        expected = library.query_page(0, 40, category, query, exclude)
        assert [entry.rel_path for entry in page] == [
            entry.rel_path for entry in expected
        ]
        assert total == library.count_matching(category, query, exclude)


def test_page_with_total_reports_total_beyond_the_page(library: Library) -> None:
    seed(library, count=200)
    # «00» في الاسم لا في المسار: المسار صار يُسأل حين يُكتب مساراً (قرار
    # Main 18:58)، فاختبار التقطيع لا يعتمد عليه.
    page, total = library.page_with_total(0, 10, None, "00")
    assert len(page) == 10
    assert total == 200


def test_empty_result_reports_zero_total(library: Library) -> None:
    seed(library, count=50)
    page, total = library.page_with_total(0, 10, None, "لا شيء يطابق")
    assert page == []
    assert total == 0


def selects(seen: list[str]) -> list[str]:
    return [sql for sql in seen if sql.lstrip().upper().startswith("SELECT")]


def test_filtered_page_costs_one_scan(library: Library) -> None:
    """البحث كان يمسح الجدول مرتين: مرة للعدّ ومرة للصفحة.

    الآن مسح واحد يجمع المسارات، ثم قراءة بالمفتاح لسجلات الصفحة.
    """
    seed(library, count=500)
    seen = statements(library)
    library.page_with_total(0, 40, None, "0123")
    assert len(selects(seen)) == 2


def test_second_page_of_a_search_does_not_rescan(library: Library) -> None:
    """التمرير كان يعيد المسح الكامل لكل صفحة."""
    seed(library, count=500)
    library.page_with_total(0, 40, None, "01")
    expected_total = library.count_matching(None, "01", None)
    expected_page = [entry.rel_path for entry in library.query_page(40, 40, None, "01")]
    seen = statements(library)
    page, total = library.page_with_total(40, 40, None, "01")
    assert total == expected_total
    assert [entry.rel_path for entry in page] == expected_page
    assert len(selects(seen)) == 1


def test_search_cache_is_dropped_after_a_change(library: Library) -> None:
    """نتيجة محفوظة لا تُعرض بعد إضافة صورة تطابق البحث."""
    seed(library, count=40)
    before = library.filtered_paths(None, "0003")
    assert before
    library.conn.execute(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        (
            "c0/99999.jpg",
            "c0",
            "99999.jpg",
            "2026-02-01 03:04:05",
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
            "2026-01-01 00:00:00",
            "2026-01-01 00:00:00",
        ),
    )
    library.conn.commit()
    after = library.filtered_paths(None, "0003")
    assert "c0/99999.jpg" not in after
    assert library.filtered_paths(None, "99999") == ["c0/99999.jpg"]


def test_search_cache_skips_oversized_results(library: Library, monkeypatch) -> None:
    """بحث يطابق كل الصور لا يُحفظ كاملاً في الذاكرة."""
    seed(library, count=60, categories=1)
    monkeypatch.setattr(type(library), "SEARCH_CACHE_LIMIT", 10)
    paths = library.filtered_paths(None, "00")
    assert len(paths) == 60
    assert library._filtered_cache is None


def test_unfiltered_page_stays_two_cheap_statements(library: Library) -> None:
    """بلا فلتر العدّ من الفهرس: مسحان رخيصان أفضل من مسح كامل واحد."""
    seed(library, count=500)
    seen = statements(library)
    library.page_with_total(0, 40, None, "")
    selects = [sql for sql in seen if sql.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 2


def test_summary_counts_matches_individual_counts(library: Library, tmp_path: Path) -> None:
    seed(library, count=30)
    library.conn.execute(
        "UPDATE items SET status = 'missing' WHERE rel_path = 'c0/00000.jpg'"
    )
    library.conn.execute(
        "UPDATE items SET status = 'trashed' WHERE rel_path = 'c1/00001.jpg'"
    )
    library.conn.execute(
        "UPDATE items SET thumb = 'Thumbnails/x.jpg' WHERE rel_path = 'c2/00002.jpg'"
    )
    library.record_thumb_failure("c0/00003.jpg", "صورة تالفة")
    library.conn.commit()

    summary = library.summary_counts()
    assert summary["ok"] == library.count("ok")
    assert summary["missing"] == library.count("missing")
    assert summary["pending"] == library.summary_counts()["pending"]


def test_pending_excludes_failed_thumbs(library: Library) -> None:
    seed(library, count=10)
    before = library.summary_counts()["pending"]
    library.record_thumb_failure("c0/00000.jpg", "صورة تالفة")
    assert library.summary_counts()["pending"] == before - 1


def test_successful_thumb_clears_its_failure(library: Library, tmp_path: Path) -> None:
    """صورة فشلت ثم نجحت لا تبقى محسوبة كفشل، وإلا ظل شريط التجهيز معروضاً."""
    image = tmp_path / "Data" / "c0" / "00000.jpg"
    image.parent.mkdir(parents=True)
    Image.new("RGB", (80, 60), (20, 30, 40)).save(image)
    library.conn.execute(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        (
            "c0/00000.jpg",
            "c0",
            "00000.jpg",
            "2026-01-01 03:04:05",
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
            "2026-01-01 00:00:00",
            "2026-01-01 00:00:00",
        ),
    )
    library.conn.commit()
    library.record_thumb_failure("c0/00000.jpg", "خطأ عابر")
    assert library.summary_counts()["pending"] == 0

    entry = library.query_page(0, 5, None, "00000")[0]
    assert entry.rel_path == "c0/00000.jpg"
    assert library.ensure_thumbnail(entry) is not None

    assert library.summary_counts()["pending"] == 0
    assert library.conn.execute(
        "SELECT COUNT(*) FROM thumb_failures WHERE rel_path = 'c0/00000.jpg'"
    ).fetchone()[0] == 0
    assert "c0/00000.jpg" not in library.next_missing_thumbs(50)


def test_categories_include_root_and_empty_folders(library: Library) -> None:
    seed(library, count=6, categories=2)
    library.conn.execute(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        (
            "root.jpg",
            "",
            "root.jpg",
            "2026-01-02 03:04:05",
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
            "2026-01-01 00:00:00",
            "2026-01-01 00:00:00",
        ),
    )
    library.conn.commit()
    categories = library.categories()
    assert "" in categories
    assert categories[0] == ""
    assert {"c0", "c1"} <= set(categories)


def test_category_counts_read_from_the_index(library: Library) -> None:
    seed(library, count=90, categories=3)
    seen = statements(library)
    counts = library.category_counts()
    assert counts["c0"] == 30
    assert len([sql for sql in seen if sql.lstrip().upper().startswith("SELECT")]) == 1
