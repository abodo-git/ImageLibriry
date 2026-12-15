"""قاعدة: نقرة على صورة لا تُبتلع حين لا يقرأ الفهرس.

قيس قبل الإصلاح (08:05): ``show_detail`` مع فهرس مقفل يرفع من المعالج
(``OperationalError: database is locked``)، ولا تُقال كلمة، وشاشة المكتبة تبقى
كما هي (``same_content=True``). فيضغط المستخدم على صورة فلا تفتح، ولا سبب.

والآن السبب يُقال بكلمات المستخدم، والشاشة السابقة تبقى، والحالة لا تدّعي
شاشة تفاصيل ليست هناك.
"""

from __future__ import annotations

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
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, page, library


def failure_lines(page: FakePage) -> list[str]:
    return [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar)
        and isinstance(item.content, ft.Text)
        and "تعذر" in item.content.value
    ]


def test_a_locked_index_while_opening_a_photo_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    entry = library.all_entries()[0]
    try:
        before = app.root.content

        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.folder_of = locked  # type: ignore[method-assign]
        app.show_detail(entry)  # لا استثناء يخرج إلى المعالج

        lines = failure_lines(page)
        assert lines, "لم تُقل كلمة عن الفشل"
        assert "مشغول" in lines[-1], lines[-1]
        assert "database is locked" not in lines[-1], lines[-1]
        assert app.root.content is before, "مُسحت الشاشة السابقة"
        assert app.current is not entry, "الحالة تدّعي شاشة تفاصيل لم تُرسم"
    finally:
        library.close()


def test_a_good_open_still_draws_the_photo(tmp_path: Path) -> None:
    """الحارس لا يبتلع الطريق السليم."""
    app, page, library = build(tmp_path)
    entry = library.all_entries()[0]
    try:
        before = app.root.content
        app.show_detail(entry)
        assert app.root.content is not before, "لم تُبنَ شاشة التفاصيل"
        assert app.current is entry
        assert failure_lines(page) == []
    finally:
        library.close()
