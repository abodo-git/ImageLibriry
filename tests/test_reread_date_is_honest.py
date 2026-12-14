"""إعادة قراءة التاريخ لا تجعل تخميناً حقيقة.

اسم بلا تاريخ: يُقرأ وقت الملف بديلاً، وهو تخمين - فتُكتب «ساعته غير معروفة»
كما يكتبها الاستيراد بالمصدر نفسه. وإن تعذّرت قراءة وقت الملف لا يُنسب تاريخ
قديم إلى مصدر لم يأتِ منه.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from core import Library, UserFacingValueError


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    # اسم بلا تاريخ: وقت الملف هو المصدر الوحيد المتاح.
    Image.new("RGB", (400, 300), (30, 90, 160)).save(folder / "IMG_0002.jpg", quality=92)
    Image.new("RGB", (400, 300), (30, 90, 160)).save(
        folder / "2026-05-01_101010.jpg", quality=92
    )
    lib = Library(root=root, scan_now=False)
    lib.scan()
    yield lib
    lib.close()


def _entry(lib: Library, name: str):
    return next(e for e in lib.entries.values() if e.path.name == name)


def test_the_file_time_is_written_as_a_guess(library: Library) -> None:
    lib = library
    entry = _entry(lib, "IMG_0002.jpg")
    assert lib.row(entry.rel_path)["time_known"] == 0, "الاستيراد نفسه كتبها تخميناً"

    lib.reread_date(entry)

    row = lib.row(entry.rel_path)
    assert row["date_source"] == "mtime"
    assert row["time_known"] == 0, "وقت الملف كُتب وكأنه وقت تصوير معروف"
    # والتاريخ هو وقت الملف نفسه، لا تاريخ آخر.
    assert row["date"] == datetime.fromtimestamp(
        entry.path.stat().st_mtime
    ).isoformat(sep=" ", timespec="seconds")


def test_an_unreadable_file_time_writes_nothing(library: Library) -> None:
    lib = library
    entry = _entry(lib, "IMG_0002.jpg")
    before = dict(lib.row(entry.rel_path))
    entry.path.unlink()

    with pytest.raises(UserFacingValueError):
        lib.reread_date(entry)

    after = dict(lib.row(entry.rel_path))
    assert after["date"] == before["date"]
    assert after["date_source"] == before["date_source"], (
        "نُسب التاريخ القديم إلى وقت الملف"
    )
    assert after["time_known"] == before["time_known"]


def test_a_name_with_a_date_is_read_from_the_name(library: Library) -> None:
    """ضبط مقابل: التاريخ في الاسم يُقرأ من الاسم، ومصدره الاسم."""
    lib = library
    entry = _entry(lib, "2026-05-01_101010.jpg")

    lib.reread_date(entry)

    row = lib.row(entry.rel_path)
    assert row["date_source"] == "name"
    assert row["date"] == "2026-05-01 10:10:10"
