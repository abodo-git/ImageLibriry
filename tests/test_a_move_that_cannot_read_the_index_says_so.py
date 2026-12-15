"""قاعدة: نقل صورة يقرأ الفهرس قبل أن يكتب، وفشل القراءة يُقال.

قيس قبل الإصلاح (07:14): ``_apply_move`` كانت تحرس الكتابة وحدها
(``move_to_category``)، والقراءتان قبلها — ``folder_of`` و``identical_photo_in``
— بلا حارس. فهرس مقفل يرفع من المعالج، والحوار أُغلق قبل النداء، فلا رسالة
ولا نقل ولا تفسير: الزرّ يبدو كأنه لم يُضغط، والصورة باقية في مكانها.

والآن السبب يُقال بكلمات المستخدم باسم الصورة، والنقل لا يُدّعى.
"""

from __future__ import annotations

import errno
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


def test_a_locked_index_at_the_first_read_is_said_and_nothing_is_moved(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    entry = library.all_entries()[0]
    before = entry.rel_path
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.folder_of = locked  # type: ignore[method-assign]
        assert app._apply_move(entry, "هدف") is False

        line = said(page)
        assert "مشغول" in line, line
        assert "database is locked" not in line, line
        assert library.all_entries()[0].rel_path == before, "نُقلت رغم أن القراءة فشلت"
    finally:
        library.close()


def test_a_locked_index_at_the_twin_check_is_said_and_nothing_is_moved(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    entry = library.all_entries()[0]
    before = entry.rel_path
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.identical_photo_in = locked  # type: ignore[method-assign]
        assert app._apply_move(entry, "هدف") is False

        line = said(page)
        assert "مشغول" in line, line
        assert library.all_entries()[0].rel_path == before, "نُقلت رغم أن الفحص فشل"
    finally:
        library.close()


def test_a_full_disk_at_the_move_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    entry = library.all_entries()[0]
    try:
        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        library.move_to_category = full  # type: ignore[method-assign]
        assert app._apply_move(entry, "هدف") is False

        line = said(page)
        assert "القرص ممتلئ" in line, line
        assert "No space left" not in line, line
    finally:
        library.close()
