"""تصدير دفعة فيها اسمان متطابقان: الرسالة تقول ما صار باسم آخر.

صورتان بالاسم الجذري نفسه (``IMG_0002.jpg`` من تصنيفين) تُصدَّران معاً فتقع
الثانية ``IMG_0002_2.jpg``، وكانت الرسالة تقول العدد والمجلد ولا تسمّي شيئاً.
فمن يريد «تصدير تلك الصورة» يجد ملفين متشابهي الاسم ولا يعرف أيهما بلا أن
يفتح الاثنين.

والتصدير المفرد يطبع ``target.name`` أصلاً، فالفراغ كان في سطر الدفعة وحده.
"""

from __future__ import annotations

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


def make_library(root: Path) -> Library:
    for category in ("a", "b"):
        folder = root / "Data" / category
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 150), (30, 90, 160)).save(folder / "IMG_0002.jpg")
    library = Library(root=root)
    library.scan()
    return library


def test_a_batch_export_reports_the_file_that_had_to_be_renamed(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        entries = list(library.all_entries())
        assert len(entries) == 2

        report = library.export_entries(entries)

        assert report.written == 2
        written = sorted(path.name for path in library.edited_dir.iterdir())
        assert written == sorted(["IMG_0002-edited.jpg", "IMG_0002-edited-2.jpg"]), written
        assert report.renamed == ["IMG_0002-edited-2.jpg"], (
            f"لم يُقل الاسم الثاني: {report.renamed}"
        )
    finally:
        library.close()


def test_a_batch_export_without_a_collision_reports_nothing_renamed(
    tmp_path: Path,
) -> None:
    """ولا يُقال شيء حين لم يقع شيء: الجملة تصف ما جرى."""
    root = tmp_path / "lib"
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (200, 150), (30, 90, 160)).save(folder / "IMG_0002.jpg")
    Image.new("RGB", (200, 150), (60, 90, 160)).save(folder / "IMG_0003.jpg")
    library = Library(root=root)
    try:
        report = library.export_entries(list(library.all_entries()))
        assert report.written == 2
        assert report.renamed == []
    finally:
        library.close()


def test_the_batch_message_names_the_renamed_file(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        entries = list(library.all_entries())
        app.selected = {entry.rel_path: entry for entry in entries}

        app._batch_export(None)

        said = " ".join(
            dialog.content.value
            for dialog in app.page.dialogs
            if isinstance(dialog, (ft.SnackBar,))
        )
        assert "IMG_0002-edited-2.jpg" in said, f"لم يُسمَّ الملف في الرسالة: {said}"
        assert "باسم آخر" in said
    finally:
        library.close()
