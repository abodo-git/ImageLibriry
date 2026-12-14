"""قاعدة: تاريخ يكتبه صاحب المكتبة يُقرأ من السطر في اللحظة نفسها.

كان ``set_date`` يُقاس على العمود وحده: الصف يقول 2024-05-06. واللوحة لا تقرأ
الصف، تقرأ ``entry.date`` و``entry.time_known`` وتبني منهما السطر
(``ui/detail.py``)، وشريحة «تاريخ مخمَّن» تقرأ ``date_source``. فالتاريخ الذي
يُكتب ولا يصل إلى السطر ولا يُخرج الصورة من الشريحة هو تاريخ لم يرَ صاحبه.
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


def one_guessed_photo(tmp_path: Path) -> tuple[Library, object]:
    library = make_library(tmp_path / "lib")
    source = a_photo(tmp_path / "outside", "IMG_0001.jpg", 1600000000)
    library.import_files([source])
    entry = library.all_entries()[0]
    assert library.paths_with_guessed_date() == [entry.rel_path], (
        "التمهيد فاشل: الصورة ليست مخمَّنة التاريخ، فلا يقيس الاختبار ما ادّعاه"
    )
    return library, entry


def test_the_typed_date_is_the_line_and_leaves_the_guessed_chip(tmp_path: Path) -> None:
    library, entry = one_guessed_photo(tmp_path)
    try:
        before = entry.display_date
        assert "·" not in before, before  # وقت مجهول: التاريخ وحده

        library.set_date(entry, datetime(2024, 5, 6, 7, 8, 9))

        assert entry.display_date == "2024-05-06 · 07:08", entry.display_date
        assert entry.display_date != before, "السطر لم يتغيّر بعد أن كُتب التاريخ"
        assert library.paths_with_guessed_date() == [], (
            "بقي في «تاريخ مخمَّن» بعد أن كتب صاحبه تاريخه"
        )
    finally:
        library.close()


def test_a_guessed_source_stays_in_the_chip_and_shows_no_clock(tmp_path: Path) -> None:
    """والمصدر يُقال: تاريخ مأخوذ من وقت الملف يبقى مخمَّناً ولا يدّعي ساعة."""
    library, entry = one_guessed_photo(tmp_path)
    try:
        library.set_date(entry, datetime(2024, 5, 6), time_known=False, source="mtime")
        assert entry.display_date == "2024-05-06", entry.display_date
        assert library.paths_with_guessed_date() == [entry.rel_path]
    finally:
        library.close()


def test_the_line_survives_a_reopen(tmp_path: Path) -> None:
    library, entry = one_guessed_photo(tmp_path)
    rel_path = entry.rel_path
    try:
        library.set_date(entry, datetime(2024, 5, 6, 7, 8, 9))
    finally:
        library.close()

    again = Library(root=tmp_path / "lib")
    try:
        assert again.entries[rel_path].display_date == "2024-05-06 · 07:08"
        assert again.paths_with_guessed_date() == []
    finally:
        again.close()


def test_the_line_is_the_entry_not_only_the_row(tmp_path: Path) -> None:
    """الضابط: كتابة الصف وحدها لا تُحرّك السطر، فالسطر يقرأ الكائن في الذاكرة."""
    library, entry = one_guessed_photo(tmp_path)
    try:
        before = entry.display_date
        library.conn.execute(
            "UPDATE items SET date = ?, time_known = 1, date_source = 'user'"
            " WHERE rel_path = ?",
            ("2024-05-06 07:08:09", entry.rel_path),
        )
        library.conn.commit()

        assert library.row(entry.rel_path)["date"] == "2024-05-06 07:08:09"
        assert entry.display_date == before, (
            "السطر تحرّك من كتابة الصف وحدها، فالاختبار الأول يقيس قاعدة البيانات لا الواجهة"
        )
    finally:
        library.close()
