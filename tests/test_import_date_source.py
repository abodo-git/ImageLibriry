"""الإضافة من خارج البرنامج تقول من أين جاء التاريخ، كما يقول الفحص.

قبل هذا: صورة تُضاف باسم بلا تاريخ كانت تُؤرَّخ بوقت نسخها ثم تُكتب
``date_source = 'name'`` و``time_known = 1``. ثلاث دعاوى في صفّ واحد: المصدر
ليس الاسم، والساعة ليست معلومة، والصورة تغيب عن شريحة «تاريخ مخمَّن» التي
وُجدت لتجدها.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def make_library(root: Path) -> Library:
    (root / "Data").mkdir(parents=True)
    return Library(root=root)


def a_photo(folder: Path, name: str, stamp: float) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (200, 150), (10, 20, 30)).save(path)
    os.utime(path, (stamp, stamp))
    return path


def test_a_name_without_a_date_is_a_guessed_date_not_a_named_one(
    tmp_path: Path,
) -> None:
    """اسم بلا تاريخ: المصدر mtime، والساعة غير معلومة، والصورة في الشريحة."""
    library = make_library(tmp_path / "lib")
    try:
        stamp = 1600000000  # 2020-09-13
        source = a_photo(tmp_path / "outside", "IMG_9999.jpg", stamp)
        report = library.import_files([source])
        assert report.added == 1, report

        row = next(
            library.conn.execute(
                "SELECT rel_path, date, date_source, time_known FROM items"
            )
        )
        assert row["date_source"] == "mtime", "تاريخ النسخ نُسب إلى الاسم"
        assert row["time_known"] == 0, "ادّعى ساعة لم يعرفها"
        assert row["date"] == datetime.fromtimestamp(stamp).isoformat(sep=" "), (
            row["date"]
        )
        assert library.paths_with_guessed_date() == [row["rel_path"]], (
            "الصورة المخمَّنة لا تظهر في شريحة «تاريخ مخمَّن»"
        )
    finally:
        library.close()


def test_a_name_with_a_date_stays_a_named_date(tmp_path: Path) -> None:
    """اسم يحمل تاريخاً: المصدر name، والساعة معروفة، ولا يظهر في الشريحة."""
    library = make_library(tmp_path / "lib")
    try:
        source = a_photo(tmp_path / "outside", "2021-03-04_050607.jpg", 1600000000)
        report = library.import_files([source])
        assert report.added == 1, report
        row = next(
            library.conn.execute(
                "SELECT rel_path, date, date_source, time_known FROM items"
            )
        )
        assert row["date_source"] == "name"
        assert row["time_known"] == 1
        assert row["date"] == "2021-03-04 05:06:07"
        assert library.paths_with_guessed_date() == []
    finally:
        library.close()
