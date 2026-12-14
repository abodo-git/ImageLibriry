"""تصحيح تاريخ مجموعة من مصادره الحقيقية: الصورة، ووقت الملف، لا التخمين.

الحوار الواحد للصورة الواحدة صار يعرف المصدرين (1a6365b)، وهذا نظيره
للمحدَّد: كل صورة تُقرأ من مصدرها هي، وما لا تاريخ له في ذلك المصدر يُترك
كما هو ويُعدّ - ولا تُكتب فيه قيمة مخترعة، ولا تُنسب إلى يد صاحبه.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_date_correction import walk
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, taken: list[str | None]) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index, stamp in enumerate(taken):
        image = Image.new("RGB", (300, 200), (30 + index * 20, 90, 160))
        path = folder / f"IMG_000{index + 1}.jpg"
        if stamp is None:
            image.save(path)
        else:
            exif = Image.Exif()
            exif[36867] = stamp
            image.save(path, exif=exif)
    library = Library(root=root)
    library.scan()
    return library


def test_a_batch_can_read_each_photo_from_its_own_data(tmp_path: Path) -> None:
    """صورة ببيانات وصورة بلاها: الأولى تُؤرَّخ من صورتها، والثانية تُعدّ ولا تُمسّ."""
    library = make_library(tmp_path, ["2019:05:04 10:00:00", None])
    try:
        # تاريخان صحّحهما بيده خطأً: القراءة من المصدر يجب أن تُعيد الحقيقي
        for entry in library.all_entries():
            library.set_date(entry, datetime(2001, 1, 1), True)
        before = library.row("d/IMG_0002.jpg")
        assert before is not None
        report = library.correct_dates(list(library.all_entries()), source="exif")
        assert report.changed == 1, report
        assert report.skipped == 1, report
        assert report.failed == 0, report

        first = library.row("d/IMG_0001.jpg")
        assert first is not None
        assert first["date"] == "2019-05-04 10:00:00"
        assert first["date_source"] == "exif"
        assert first["time_known"] == 1
        second = library.row("d/IMG_0002.jpg")
        assert second is not None
        assert second["date"] == before["date"], "صورة بلا بيانات تغيّر تاريخها"
        assert second["date_source"] == before["date_source"]
    finally:
        library.close()


def test_a_batch_can_read_the_file_time_without_a_clock(tmp_path: Path) -> None:
    """وقت الملف: تاريخ بلا ساعة لكل صورة، ولا يُنسب إلى يد صاحبه."""
    library = make_library(tmp_path, [None, None])
    try:
        # تاريخهما الآن تاريخه هو، ووقت الملف ما زال على القرص
        for entry in library.all_entries():
            library.set_date(entry, datetime(2001, 1, 1), True)
        report = library.correct_dates(list(library.all_entries()), source="mtime")
        assert report.changed == 2, report
        for rel in ("d/IMG_0001.jpg", "d/IMG_0002.jpg"):
            row = library.row(rel)
            assert row is not None
            assert row["date_source"] == "mtime"
            assert row["time_known"] == 0, "ادّعى ساعة لم يعرفها"
    finally:
        library.close()


def test_the_dialog_offers_the_four_sources_and_runs_the_chosen_one(
    tmp_path: Path,
) -> None:
    """الحوار: أربعة مصادر، والمنفَّذ هو المختار - لا الافتراضي."""
    library = make_library(tmp_path, ["2019:05:04 10:00:00", None])
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.selected = {entry.rel_path: entry for entry in library.all_entries()}
        app._batch_date_dialog()
        dialog = app.page.dialogs[-1]
        radios = [
            control for control in walk(dialog) if isinstance(control, ft.Radio)
        ]
        assert {radio.value for radio in radios} == {
            "name",
            "exif",
            "mtime",
            "typed",
        }, [radio.value for radio in radios]

        group = next(
            control for control in walk(dialog) if isinstance(control, ft.RadioGroup)
        )
        group.value = "exif"
        next(
            control for control in walk(dialog) if isinstance(control, ft.FilledButton)
        ).on_click(None)

        first = library.row("d/IMG_0001.jpg")
        assert first is not None
        assert first["date_source"] == "exif", "المنفَّذ ليس المصدر المختار"
        second = library.row("d/IMG_0002.jpg")
        assert second is not None
        assert second["date_source"] != "exif", "صورة بلا بيانات نُسبت إليها"
    finally:
        library.close()


def test_the_result_names_where_it_looked(tmp_path: Path) -> None:
    """النتيجة تقول في أي مصدر بحثت عن التاريخ، لا «اسمها» دائماً."""
    library = make_library(tmp_path, [None])
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        report = library.correct_dates(list(library.all_entries()), source="exif")
        assert report.skipped == 1
        line = app._date_report_line(report, "بياناتها")
        assert "بياناتها" in line, line
        assert "اسمها" not in line, line
    finally:
        library.close()


def test_a_typed_batch_is_still_his(tmp_path: Path) -> None:
    """المكتوب بيده في حوار المجموعة يبقى تاريخه، لا تاريخ مصدر آخر."""
    library = make_library(tmp_path, ["2019:05:04 10:00:00"])
    try:
        report = library.correct_dates(
            list(library.all_entries()), date=datetime(2001, 2, 3, 4, 5), time_known=True
        )
        assert report.changed == 1, report
        row = library.row("d/IMG_0001.jpg")
        assert row is not None
        assert row["date_source"] == "user", "تاريخ كتبه في المجموعة نُسب لغيره"
        assert row["date"] == "2001-02-03 04:05:00"
    finally:
        library.close()
