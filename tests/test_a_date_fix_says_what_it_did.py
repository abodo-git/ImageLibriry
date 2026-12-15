"""قاعدة: سطر تصحيح التاريخ يقول ما وقع، لا ما كان مرشَّحاً ولا تفريغ صفّ.

قيس قبل الإصلاح (15:25) على ثلاث صور:
1. فشل صورة واحدة في التصحيح أعطى: «تعذّرت صورة واحدة: Entry(rel_path=…,
   content_hash='676:785…', mtime=1797297947.09, status='ok', …)» — تفريغ
   dataclass كامل في وجه صاحب المكتبة.
2. وملف غائب مع مصدر يحتاج الملف (بيانات الصورة) عُدّ «بلا تاريخ في
   بياناتها»: سببٌ يبعثه يفتح صورة ليست على القرص.
3. وحين لا يتغيّر شيء كان الرأس «صُحّح تاريخ لا صور من 3 صور»: رأس يقول
   فعلاً عن صفر.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, names: list[str]) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        Image.new("RGB", (200, 150), (30 + index * 20, 90, 160)).save(folder / name)
    library = Library(root=root)
    library.scan()
    return library


def with_app(library: Library):
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app


def test_a_failed_photo_is_named_and_not_dumped(tmp_path: Path) -> None:
    library = make_library(
        tmp_path, ["2026-05-01_101010.jpg", "2026-05-02_101010.jpg"]
    )
    app = with_app(library)
    try:
        entries = list(library.all_entries())
        wrong = datetime(1999, 1, 1, 12, 0)
        for entry in entries:
            library.set_date(entry, wrong, True, "user")

        victim = entries[0]
        real = library.set_date

        def boom(entry, *args, **kwargs):
            if entry.rel_path == victim.rel_path:
                raise OSError("permission denied")
            return real(entry, *args, **kwargs)

        library.set_date = boom
        report = library.correct_dates(entries, from_name=True)
        said = app._date_report_line(report, "اسمها")

        assert report.failed == 1, report.failed
        assert report.failure_name == victim.name, report.failure_name
        assert victim.name in said, said
        assert "Entry(" not in said, said
        assert "content_hash" not in said, said
    finally:
        library.close()


def test_a_gone_file_is_named_by_its_absence_not_by_missing_data(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path, ["a.jpg", "b.jpg", "c.jpg"])
    app = with_app(library)
    try:
        entries = list(library.all_entries())
        victim = entries[0]
        victim.path.unlink()

        report = library.correct_dates(entries, source="exif")
        said = app._date_report_line(report, "بياناتها")

        assert [entry.rel_path for entry in report.gone] == [victim.rel_path], report.gone
        assert report.skipped == 2, report.skipped
        assert GONE_FILE in said, said
        assert victim.name in said, said
        # الباقي بلا بيانات، والغائب بغيابه: عدّان لا يُخلطان.
        assert "صورتان بلا تاريخ في بياناتها" in said, said
    finally:
        library.close()


def test_nothing_changed_does_not_open_with_corrected_zero(tmp_path: Path) -> None:
    library = make_library(
        tmp_path, ["2026-05-01_101010.jpg", "IMG_0002.jpg", "2026-06-02.jpg"]
    )
    app = with_app(library)
    try:
        report = library.correct_dates(list(library.all_entries()), from_name=True)
        said = app._date_report_line(report, "اسمها")

        assert report.changed == 0, report.changed
        assert said.startswith("لم يتغيّر تاريخ صورة من"), said
        assert "صُحّح تاريخ لا صور" not in said, said
    finally:
        library.close()
