"""قاعدة: إعادة قراءة التاريخ من الاسم تُقرأ من السطر، وتقول مصدرها بصدق.

``reread_date`` كان يُقاس على القيمة المُعادة وحدها. والقيمة المُعادة ليست ما
يراه صاحب المكتبة: اللوحة تقرأ ``entry.date`` و``entry.time_known``، والشريحة
تقرأ ``date_source``. وثلاث دعاوى تسكن هذا المسار: اسم فيه تاريخ، واسم بلا
تاريخ (فوقت الملف بديل، لا ساعة التقاط)، ووقت ملفّ لا يُقرأ (فلا يُكتب شيء).
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from core import Library, UserFacingValueError


def make_library(root: Path) -> Library:
    (root / "Data").mkdir(parents=True)
    return Library(root=root)


def a_photo(folder: Path, name: str, stamp: float) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (200, 150), (10, 20, 30)).save(path)
    os.utime(path, (stamp, stamp))
    return path


def test_a_name_with_a_date_becomes_the_line_and_leaves_the_chip(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        source = a_photo(tmp_path / "outside", "2021-03-04_050607.jpg", 1600000000)
        library.import_files([source])
        entry = library.all_entries()[0]
        # تاريخ مُشوَّه مكتوب بيد: هو ما يجب أن تُصلحه إعادة القراءة.
        library.set_date(entry, datetime(1999, 1, 1), time_known=False, source="mtime")
        assert library.paths_with_guessed_date() == [entry.rel_path]
        before = entry.display_date

        parsed = library.reread_date(entry)

        assert parsed == datetime(2021, 3, 4, 5, 6, 7), parsed
        assert entry.display_date == "2021-03-04 · 05:06", entry.display_date
        assert entry.display_date != before
        assert library.paths_with_guessed_date() == [], (
            "بقي مخمَّنًا بعد أن قُرئ من الاسم"
        )
        assert library.row(entry.rel_path)["date_source"] == "name"
    finally:
        library.close()


def test_a_name_without_a_date_keeps_the_clock_unknown(tmp_path: Path) -> None:
    """وقت الملف بديل عن التاريخ، لا ساعة التقاط: السطر بلا وقت، ويبقى مخمَّنًا."""
    library = make_library(tmp_path / "lib")
    try:
        stamp = 1600000000
        source = a_photo(tmp_path / "outside", "IMG_9999.jpg", stamp)
        library.import_files([source])
        entry = library.all_entries()[0]

        library.reread_date(entry)

        assert entry.date == datetime.fromtimestamp(stamp)
        assert entry.time_known is False, "ادّعى ساعة لم يعرفها"
        assert "·" not in entry.display_date, entry.display_date
        assert library.paths_with_guessed_date() == [entry.rel_path]
        assert library.row(entry.rel_path)["date_source"] == "mtime"
    finally:
        library.close()


def test_an_unreadable_file_time_writes_nothing_and_says_so(tmp_path: Path) -> None:
    """لا تاريخ في الاسم ووقت الملف لا يُقرأ: الخطأ يُقال، والصفّ لا يُنسب إلى mtime."""
    library = make_library(tmp_path / "lib")
    try:
        source = a_photo(tmp_path / "outside", "IMG_0002.jpg", 1600000000)
        library.import_files([source])
        entry = library.all_entries()[0]
        library.set_date(entry, datetime(2001, 2, 3, 4, 5, 6))
        before_line = entry.display_date

        entry.path.unlink()

        with pytest.raises(UserFacingValueError):
            library.reread_date(entry)

        assert entry.display_date == before_line, "تغيّر السطر رغم أن القراءة فشلت"
        row = library.row(entry.rel_path)
        assert row["date_source"] == "user", "نُسب إلى وقت ملف لم يُقرأ"
        assert row["date"] == "2001-02-03 04:05:06", row["date"]
    finally:
        library.close()


def test_the_line_survives_a_reopen(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        source = a_photo(tmp_path / "outside", "2021-03-04_050607.jpg", 1600000000)
        library.import_files([source])
        entry = library.all_entries()[0]
        rel_path = entry.rel_path
        library.reread_date(entry)
    finally:
        library.close()

    again = Library(root=tmp_path / "lib")
    try:
        assert again.entries[rel_path].display_date == "2021-03-04 · 05:06"
    finally:
        again.close()
