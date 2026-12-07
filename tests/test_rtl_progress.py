"""شريط التقدّم يمتلئ من اليمين في كل حوار، لا في الحوار الذي لاحظناه.

Flet يملأ الشريط من اليسار ولو كانت الصفحة عربية: قيس على الشاشة عند 50%
وعند 90%، فكان الامتلاء ملتصقاً بالطرف الأيسر والفراغ على اليمين، وهو عكس
اتجاه القراءة. الحل ``rtl=True`` على الشريط نفسه، وهذه الاختبارات تجعل القاعدة
تنسحب على كل شريط في التطبيق: شريط جديد لا يمر من المصنع يُسقط الاختبار.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from test_ui_flows import FakePage

import main as app_module
from core import Library
from ui import base as base_module


def app_sources() -> list[Path]:
    ui_dir = Path(base_module.__file__).parent
    return [Path(app_module.__file__), *sorted(ui_dir.glob("*.py"))]


def test_no_progress_bar_is_built_outside_the_rtl_factory() -> None:
    offenders: list[str] = []
    for path in app_sources():
        inside_factory = False
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            stripped = line.strip()
            if stripped.startswith("def "):
                inside_factory = stripped.startswith("def rtl_progress_bar")
            if "ft.ProgressBar(" in line and not inside_factory:
                offenders.append(f"{path.name}:{number}")
    assert offenders == [], (
        "شريط تقدّم يُبنى خارج rtl_progress_bar في: " + "، ".join(offenders)
    )


def test_the_factory_mirrors_the_bar() -> None:
    bar = base_module.rtl_progress_bar(0.5)
    assert bar.rtl is True
    assert bar.value == 0.5


def test_the_progress_dialog_bar_is_mirrored(tmp_path: Path) -> None:
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        bar, count, name, stop = instance.progress_dialog("التحقق من التكرار", 100)
        assert bar.rtl is True
        assert bar.value == 0
        assert "0 من 100" in count.value
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_import_dialog_bar_is_mirrored(tmp_path: Path) -> None:
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    source = tmp_path / "source"
    source.mkdir()
    try:
        instance._start_import(source)
        assert isinstance(instance._import_bar, ft.ProgressBar)
        assert instance._import_bar.rtl is True
    finally:
        instance.thumbs.stop()
        library.close()
