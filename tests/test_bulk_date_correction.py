"""تصحيح تاريخ المحدَّد: العدد الذي تغيّر فعلاً، والعدد الذي لم يكن ليتغيّر.

«صُحّح المحدَّد» و«صُحّح 412 من 400» جملتان مختلفتان، وواحدة منهما فقط قابلة
للتحقق. فالنتيجة تحمل: ما تغيّر، وما بقي على تاريخه، وما اسمه بلا تاريخ، وما
تعذّر - ولا تُعدّ واحدة منها متغيّرة إلا إذا تغيّر التاريخ فعلاً في الصفّ.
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


def test_from_name_changes_only_the_rows_whose_name_has_a_date(
    tmp_path: Path,
) -> None:
    library = make_library(
        tmp_path, ["2026-05-01_101010.jpg", "IMG_0002.jpg", "2026-06-02.jpg"]
    )
    try:
        entries = list(library.all_entries())
        # تاريخ مضبوط بيد صاحبها على صورة اسمها يحمل تاريخاً آخر
        named = library.entries["d/2026-05-01_101010.jpg"]
        library.set_date(named, datetime(2001, 2, 3, 4, 5), True)

        report = library.correct_dates(entries, from_name=True)

        assert report.planned == 3
        # الصفّ الذي ضُبط بيد صاحبه رجع إلى تاريخ اسمه: تغيّر واحد
        assert report.changed == 1, report
        assert report.skipped == 1, "IMG_0002 بلا تاريخ في اسمها ولم يُعدّ"
        # وصورة تاريخها هو تاريخ اسمها أصلاً لا تُعدّ متغيّرة
        assert report.unchanged == 1, report
        assert report.failed == 0
        assert library.row("d/2026-05-01_101010.jpg")["date"] == "2026-05-01 10:10:10"
        assert library.row("d/2026-06-02.jpg")["date"] == "2026-06-02 00:00:00"
        assert library.row("d/2026-06-02.jpg")["time_known"] == 0
        assert library.row("d/IMG_0002.jpg")["date"] != ""
    finally:
        library.close()


def test_a_row_already_on_the_wanted_date_is_not_counted_as_changed(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path, ["2026-05-01_101010.jpg"])
    try:
        report = library.correct_dates(
            list(library.all_entries()),
            date=datetime(2026, 5, 1, 10, 10, 10),
            time_known=True,
        )
        assert report.planned == 1
        assert report.changed == 0, "عُدّت متغيّرة وهي على التاريخ المطلوب"
        assert report.unchanged == 1
    finally:
        library.close()


def test_one_failure_is_named_and_the_rest_continue(tmp_path: Path, monkeypatch) -> None:
    library = make_library(
        tmp_path, ["2026-05-01_101010.jpg", "2026-06-02_101010.jpg"]
    )
    try:
        real = Library.set_date
        calls = {"n": 0}
        # تاريخان مضبوطان بيد صاحبها، فمرور «من الاسم» لا بد أن يكتب فيهما
        for entry in library.all_entries():
            real(library, entry, datetime(2001, 1, 1), True)

        # التوقيع يحمل المصدر أيضاً: ``set_date`` صار يكتب من أين جاء
        # التاريخ، والمقلّد الذي لا يعرف الوسيط الرابع يُسقط النداء كله.
        def failing(self, entry, date, time_known=True, source="user") -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError(28, "No space left on device")
            real(self, entry, date, time_known, source)

        monkeypatch.setattr(Library, "set_date", failing)
        report = library.correct_dates(list(library.all_entries()), from_name=True)
        monkeypatch.undo()

        assert calls["n"] == 2, "توقفت الحلقة عند أول فشل"
        assert report.changed == 1
        assert report.failed == 1
        assert report.failure_name and report.failure
    finally:
        library.close()


def test_the_result_says_both_counts_and_the_confirmation_says_the_scope(
    tmp_path: Path,
) -> None:
    library = make_library(
        tmp_path, ["2026-05-01_101010.jpg", "IMG_0002.jpg", "2026-06-02.jpg"]
    )
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        entries = list(library.all_entries())
        app.selected = {entry.rel_path: entry for entry in entries}

        app._batch_date_dialog(None)
        dialog = app.page.dialogs[-1]
        texts = " ".join(
            control.value
            for control in _walk(dialog)
            if isinstance(control, ft.Text) and isinstance(control.value, str)
        )
        assert "3" in texts or "ثلاث" in texts, f"التأكيد لا يقول العدد: {texts}"

        next(
            control for control in _walk(dialog) if isinstance(control, ft.FilledButton)
        ).on_click(None)

        said = " ".join(
            snack.content.value
            for snack in app.page.dialogs
            if isinstance(snack, ft.SnackBar)
        )
        assert "2" in said or "صورتان" in said, said
        assert "من 3" in said or "من ثلاث" in said, f"لا يقول المخطَّط: {said}"
        assert "اسمها" in said, f"لا يقول كم صورة بلا تاريخ في اسمها: {said}"
    finally:
        library.close()


def _walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found
