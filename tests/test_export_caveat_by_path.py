"""تحذير التصدير إلى مجلد مكتوب يُقرأ، لا يُكتب ثم يُمحى.

`_export_to_path` يفتح حواراً بمسار مكتوب، ويصدّر، ثم يغلق الحوار عند النجاح.
وكان التحذير («لم تُنقل بيانات EXIF») يُكتب في سطر الخطأ داخل ذلك الحوار ثم
يُغلق الحوار في اللحظة نفسها: لا أحد يقرأه، ويبقى المستخدم يبني على ملف نُزعت
بياناته بلا أن يعلم. التحذير الآن يعود إلى المستدعي ويُقال بعد الإغلاق.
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


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (40, 90, 160)).save(
        folder / "2026-09-01_101010.jpg", quality=92
    )
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    target = tmp_path.parent / (tmp_path.name + "-out")
    target.mkdir()
    return app, library, page, target


def _walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def _said(control) -> str:
    return " ".join(
        node.value for node in _walk(control) if isinstance(node, ft.Text)
    )


def test_the_exif_warning_survives_the_dialog_closing(tmp_path: Path, monkeypatch) -> None:
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        field = [
            control
            for control in _walk(page.dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        field.value = str(target)
        error = ft.Text("")
        monkeypatch.setattr(
            Library,
            "_export_exif",
            staticmethod(lambda image: (None, "بيانات EXIF في الصورة غير مقروءة")),
        )

        app._export_to_path(entry, field, error)

        # الحقنة وقعت: الملف كُتب فعلاً، فالتحذير تحذير نجاح لا فشل.
        written = [p for p in target.iterdir() if p.is_file()]
        assert written, "لم يُكتب ملف، فالحقنة لم تقع"
        # والحوار أُغلق، والتحذير وصل بعده إلى الشاشة.
        assert not [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        assert isinstance(page.dialogs[-1], ft.SnackBar), "التحذير لم يُقل بعد الإغلاق"
        said = _said(page.dialogs[-1])
        assert "بيانات EXIF" in said
        assert "الأصل لم يُمسّ" in said
        assert written[0].name in said, "التحذير لا يسمّي الملف الذي كُتب"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_clean_export_closes_and_says_only_that_it_worked(
    tmp_path: Path, monkeypatch
) -> None:
    """ضبط مقابل: بلا نقص بيانات، لا تحذير EXIF في أي مكان."""
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        field = [
            control
            for control in _walk(page.dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        field.value = str(target)
        error = ft.Text("")

        app._export_to_path(entry, field, error)

        assert [p for p in target.iterdir() if p.is_file()]
        assert not [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        # لا تحذير في أي مكان، ولا شيء كُتب في سطر الحوار.
        assert "EXIF" not in " ".join(_said(d) for d in page.dialogs)
        assert error.value == ""
    finally:
        app.thumbs.stop()
        library.close()
