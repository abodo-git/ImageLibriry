"""قاعدة: نموذج الإضافة لا يُبتلع حين لا يقرأ الفهرس.

قيس قبل الإصلاح (08:56): ``show_add_form`` مع فهرس مقفل يرفع من المعالج
(``OperationalError: database is locked``)، ولا يُفتح نموذج ولا تُقال كلمة
(``said=[]``). فالصورة التي أُضيفت للتوّ لا تجد نموذجاً ولا سبباً.

والآن السبب يُقال بكلمات المستخدم، والنموذج لا يُفتح نصفَ مبنيّ.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def build(tmp_path: Path):
    root = tmp_path / "lib"
    path = root / "Data" / "a" / "2026-05-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), (10, 20, 30)).save(path)
    source = tmp_path / "outside" / "p.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, page, library, source


def failure_lines(page: FakePage) -> list[str]:
    return [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar)
        and isinstance(item.content, ft.Text)
        and "تعذر" in item.content.value
    ]


def test_a_locked_index_when_opening_the_add_form_is_said(tmp_path: Path) -> None:
    app, page, library, source = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.categories = locked  # type: ignore[method-assign]
        app.show_add_form(source, dt.datetime(2026, 5, 1, 10, 10), "name")

        lines = failure_lines(page)
        assert lines, "لم تُقل كلمة عن الفشل"
        assert "مشغول" in lines[-1], lines[-1]
        assert "database is locked" not in lines[-1], lines[-1]
    finally:
        library.close()


def test_a_good_add_form_still_opens(tmp_path: Path) -> None:
    """الحارس لا يبتلع الطريق السليم."""
    app, page, library, source = build(tmp_path)
    try:
        app.show_add_form(source, dt.datetime(2026, 5, 1, 10, 10), "name")
        assert any(isinstance(item, ft.TextField) for item in page.dialogs) or page.added
        assert failure_lines(page) == []
    finally:
        library.close()
