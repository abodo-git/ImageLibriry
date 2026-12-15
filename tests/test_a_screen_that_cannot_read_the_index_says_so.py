"""قاعدة: شاشة المكتبة التي لا تقرأ الفهرس تقول لماذا، ولا تبقى صامتة.

قيس قبل الإصلاح (07:40): ``show_library`` مع فهرس مقفل يرفع من المعالج
(``OperationalError: database is locked``)، ولا تُقال كلمة، والشجرة القديمة
تبقى كما هي (``same_content=True``). فيرى المستخدم شاشة لا تتغيّر ولا تقول
لماذا: يضغط، فلا يقع شيء، ولا سبب.

والآن السبب يُقال بكلمات المستخدم، والشاشة السابقة تبقى قائمة (لا تُمسح
نصفَ مرسومة).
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


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_locked_index_while_building_the_screen_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        before = app.root.content

        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.summary_counts = locked  # type: ignore[method-assign]
        app.show_library()  # لا استثناء يخرج إلى المعالج

        line = said(page)
        assert "مشغول" in line, line
        assert "database is locked" not in line, line
        # الشاشة السابقة باقية: لا تُمسح نصفَ مرسومة.
        assert app.root.content is before
    finally:
        library.close()


def test_a_good_build_says_nothing_and_draws(tmp_path: Path) -> None:
    """الحارس لا يبتلع الطريق السليم: البناء العادي يُرسم ولا يقول شيئاً."""
    app, page, library = build(tmp_path)
    try:
        before = app.root.content
        app.show_library()
        assert app.root.content is not before, "لم تُبنَ الشاشة"
        # رسائل العمل الخلفي (بصمة الألوان) ليست فشلاً؛ المقيس ألا يكون في
        # الحوارات سطر فشل من الحارس الجديد.
        lines = [
            item.content.value
            for item in page.dialogs
            if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
        ]
        assert not [line for line in lines if "تعذر" in line], lines
    finally:
        library.close()
