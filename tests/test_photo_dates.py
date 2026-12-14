"""تاريخ الصورة: من الاسم، ثم من الصورة نفسها، ثم تخمين يُقال إنه تخمين.

اسم بلا تاريخ كان يُؤرَّخ بتاريخ تعديل الملف ويُعلَن أن وقته معروف: صورة من
2019 نُسخت اليوم تُؤرَّخ اليوم وتُعرض كأنها جديدة، وتأخذ مكانها في مكتبة
مرتّبة بالتاريخ بلا أن يقول شيء إن التاريخ مخمَّن.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def undated_photo(path: Path, taken: str | None = None, mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (120, 80), (30, 90, 160))
    if taken is None:
        image.save(path)
    else:
        exif = Image.Exif()
        exif[0x8769] = {36867: taken}
        image.save(path, exif=exif.tobytes())
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def test_a_name_with_a_date_is_used_as_is(tmp_path: Path) -> None:
    undated_photo(tmp_path / "Data" / "d" / "2018-02-03_040506.jpg")
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        assert entry.date == datetime(2018, 2, 3, 4, 5, 6)
        assert entry.time_known is True
        assert entry.date_source == "name"
    finally:
        library.close()


def test_the_capture_time_comes_from_the_photo_when_the_name_has_none(
    tmp_path: Path,
) -> None:
    """لا تاريخ في الاسم: يُقرأ وقت التصوير من EXIF قبل أي تخمين."""
    undated_photo(
        tmp_path / "Data" / "d" / "IMG_0001.jpg",
        taken="2017:03:04 05:06:07",
        mtime=1556976120,  # تاريخ تعديل مختلف تماماً
    )
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        assert entry.date == datetime(2017, 3, 4, 5, 6, 7), entry.date
        assert entry.time_known is True
        assert entry.date_source == "exif"
    finally:
        library.close()


def test_a_guessed_date_does_not_claim_a_known_time(tmp_path: Path) -> None:
    """لا اسم ولا EXIF: التاريخ من تاريخ التعديل، ولا يُدَّعى أن وقته معروف."""
    undated_photo(tmp_path / "Data" / "d" / "IMG_0002.jpg", mtime=1556976120)
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        assert entry.date == datetime.fromtimestamp(1556976120)
        assert entry.time_known is False, "تاريخ مخمَّن يُعلَن أن وقته معروف"
        assert entry.date_source == "mtime"
    finally:
        library.close()
