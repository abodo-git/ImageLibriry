"""قاعدة: «تراجع» بعد الحذف لا يصمت حين لا يستعيد.

قيس قبل الإصلاح (09:22): ``_apply_restore`` كان يمسك ``OSError`` و``ValueError``
ويسقط ``sqlite3.Error`` — وهو نفس الخطأ الموثَّق في ``run_batch`` وفي زرّ الحفظ.
وفهرس مقفل يخرج من معالج «تراجع» بلا كلمة، في الموضعين: قراءة
``data_rel_path`` (بلا حارس أصلاً) والكتابة ``restore_from_trash``. ومن فقد
صورة يظنّ أنه استعادها ثم لا يجدها، ولا يعرف لماذا.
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
    library.trash(library.all_entries()[0])
    return app, page, library


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_locked_index_when_restoring_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.restore_from_trash = locked  # type: ignore[method-assign]
        assert app._apply_restore(library.trashed_entries()[0]) is False

        line = said(page)
        assert "مشغول" in line, line
        assert "database is locked" not in line, line
        assert library.trashed_entries(), "خرجت من السلة رغم أن الاستعادة فشلت"
    finally:
        library.close()


def test_a_locked_index_at_the_read_before_the_restore_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.data_rel_path = locked  # type: ignore[method-assign]
        assert app._apply_restore(library.trashed_entries()[0]) is False

        line = said(page)
        assert "مشغول" in line, line
        assert library.trashed_entries(), "خرجت من السلة رغم أن القراءة فشلت"
    finally:
        library.close()
