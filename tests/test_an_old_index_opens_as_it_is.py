"""فهرس من قبل العمودين الجديدين يُفتح كما هو: لا إعادة فحص ولا صفّ يضيع.

قيس (08:29) على مكتبة بناها كود `v0.1.46` نفسه ثم فُتحت بالكود الحالي: 5 صفوف
و5 مصغرات في 2 مللي ثانية، والفهرس يزيد عمودين (`date_source`، `thumb_stamp`)
وجدولاً (`trash_intents`) بنفسه عند الفتح، ولا شيء يُعاد بناؤه. وفحص السلامة
يعتبر تلك الصور «لم تُقس بعد» لأن بصمة الوسم لم تكن موجودة.

والحارس هنا يبني المكتبة بالكود الحالي ثم يُزيل العمودين والجدول ليصير الفهرس
بشكل `v0.1.46`، ويعيد فتحه: العدد نفسه، والمصغرات في مكانها، والعمودان عادا،
والفحص يقول «لم تُقس» — فالصفحة لا تعِد بما لا يقيسه اختبار.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

import core
from core import Library


def build_library(root: Path) -> Library:
    for index in range(2):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 150), (30, 90, 160 + index)).save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def make_it_look_like_v0146(root: Path) -> None:
    """يُزيل ما أُضيف بعد `v0.1.46`: العمودان والجدول."""
    library = Library(root=root, scan_now=False)
    library.close()
    conn = sqlite3.connect(root / "library.db", isolation_level=None)
    try:
        conn.execute("ALTER TABLE items DROP COLUMN date_source")
        conn.execute("ALTER TABLE items DROP COLUMN thumb_stamp")
        conn.execute("DROP TABLE IF EXISTS trash_intents")
    finally:
        conn.close()


def test_an_old_index_opens_without_a_rescan_and_keeps_its_thumbnails(
    tmp_path: Path,
) -> None:
    library = build_library(tmp_path)
    thumbs = {entry.rel_path: entry.thumb_path for entry in library.all_entries()}
    library.close()
    make_it_look_like_v0146(tmp_path)

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        entries = {entry.rel_path: entry for entry in reopened.all_entries()}
        assert set(entries) == set(thumbs), "ضاع صفّ عند الفتح"
        for rel_path, thumb in thumbs.items():
            assert thumb is not None and thumb.exists(), "مصغرة اختفت من القرص"
            assert entries[rel_path].thumb_path == thumb, "المصغرة لم تُقرأ من الصفّ"
        columns = {row[1] for row in reopened.conn.execute("PRAGMA table_info(items)")}
        assert {"date_source", "thumb_stamp"} <= columns, "العمودان لم يُضافا"
        tables = {
            row[0]
            for row in reopened.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "trash_intents" in tables, "الجدول الجديد لم يُنشأ"
        report = reopened.integrity_report()
        assert len(report.unmeasured) == len(thumbs), (
            "الصور القديمة تُقرأ «مقيسة» وهي بلا بصمة وسم"
        )
        assert not report.no_thumbnail, "مصغرة قائمة تُقرأ ناقصة"
        assert core.APP_VERSION  # الصفحة تسمّي الرقم من الوسم لا من هنا
    finally:
        reopened.close()


def test_the_first_check_does_not_call_a_shown_thumbnail_missing_or_old(
    tmp_path: Path,
) -> None:
    """قيس (08:45): ثلاث مصغرات موجودة وتُعرض، والسطر يقول «ناقصة أو قديمة… فراغاً»."""
    from ui.base import integrity_rows

    library = build_library(tmp_path)
    library.close()
    conn = sqlite3.connect(tmp_path / "library.db", isolation_level=None)
    conn.execute("UPDATE items SET thumb_stamp = NULL")
    conn.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        entries = list(reopened.all_entries())
        shown = [e for e in entries if e.thumb_path is not None and e.thumb_path.exists()]
        assert len(shown) == len(entries), "الاختبار يحتاج مصغرات قائمة"
        rows = integrity_rows(reopened.integrity_report())
        said = " ".join(f"{row.found} {row.meaning}" for row in rows)
        assert "ناقصة أو قديمة" not in said, said
        assert "فراغاً" not in said, said
        assert any("لم تُقس بعد" in row.found for row in rows), said
        assert any("موجودة" in row.meaning for row in rows), said
    finally:
        reopened.close()


def test_a_genuinely_missing_thumbnail_still_says_so(tmp_path: Path) -> None:
    """الضابط الآخر: مصغرة ذهبت من القرص تُقال «ناقصة أو قديمة» كما كانت."""
    from ui.base import integrity_rows

    library = build_library(tmp_path)
    thumbs = [entry.thumb_path for entry in library.all_entries()]
    library.close()
    for thumb in thumbs:
        assert thumb is not None
        thumb.unlink()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        said = " ".join(
            f"{row.found} {row.meaning}"
            for row in integrity_rows(reopened.integrity_report())
        )
        assert "ناقصة أو قديمة" in said, said
        assert "فراغاً" in said, said
    finally:
        reopened.close()
