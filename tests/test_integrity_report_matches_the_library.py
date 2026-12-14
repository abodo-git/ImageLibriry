"""تقرير السلامة يطابق الواقع بعد الحذف والاسترجاع والنقل.

هو الجملة التي تُخبر المستخدم بحال مكتبته، فأول ما يجب أن يُحرَس صحّته: كل
مسار يسمّيه يجب أن يكون مساراً حقيقياً في الحالة التي يصفها، لا مساراً داخلياً
ولا مساراً لم يعد موجوداً. وكان يسمّي مسار السلة بعد أن صار مفتاح الصفّ هو
مساره في السلة، والمستخدم يعرف صورته بمسارها في Data.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=False)
    for name in ("p.jpg", "q.jpg"):
        folder = lib.data_dir / "a"
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / name, quality=92)
    lib.scan()
    # كل صورة لها مصغرة، وإلا قال التقرير «بلا مصغرة» عن حالة صنعها الاختبار.
    while lib.fill_missing_thumbs(10):
        pass
    yield lib
    lib.close()


def _clean(lib: Library) -> str:
    report = lib.integrity_report()
    return (
        f"rows={report.rows} missing={report.missing} untracked={report.untracked}"
        f" known_missing={report.known_missing}"
        f" missing_in_trash={report.missing_in_trash} clean={report.clean}"
    )


def test_the_report_is_clean_after_trash_restore_and_move(library: Library) -> None:
    lib = library
    entry = next(e for e in lib.entries.values() if e.rel_path == "a/p.jpg")
    lib.ensure_thumbnail(entry)

    assert lib.integrity_report().clean, _clean(lib)

    lib.trash(entry)
    report = lib.integrity_report()
    assert report.clean, _clean(lib)
    assert report.missing_in_trash == [], _clean(lib)
    # ولا يسمّي مساراً في Data لصورة ليست هناك.
    assert report.missing == [] and report.untracked == [], _clean(lib)

    lib.restore_from_trash(entry)
    report = lib.integrity_report()
    assert report.clean, _clean(lib)
    assert report.rows == 2, _clean(lib)

    lib.move_to_category(entry, "b")
    report = lib.integrity_report()
    assert report.clean, _clean(lib)
    assert report.rows == 2, _clean(lib)


def test_a_trashed_row_whose_file_is_gone_is_named_by_its_own_path(
    library: Library,
) -> None:
    """الاسم الذي يُقال هو ما يعرفه المستخدم، ويُطابق الملف الذي فُقد فعلاً."""
    lib = library
    entry = next(e for e in lib.entries.values() if e.rel_path == "a/p.jpg")
    original = entry.rel_path
    trashed = lib.trash(entry)
    trashed.unlink()

    report = lib.integrity_report()

    assert report.missing_in_trash == [original], report.missing_in_trash
    assert report.clean is False
    # ولا مسار السلة يظهر في أي حقل آخر.
    assert not [path for path in report.missing if path.startswith("Trash/")], report.missing
    assert lib.row(entry.rel_path) is not None
