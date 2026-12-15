"""قاعدة: زرّ «ربط» في حوار التكرارات لا يبتلع فشل الفهرس.

قيس قبل الإصلاح (09:47): ``link_duplicates`` مع فهرس مقفل يرفع من المعالج
(``OperationalError: database is locked``)، والحوار يبقى مفتوحاً
(``open_dialogs=1``) ولا تُقال كلمة: نقرة «ربط» لا يقع لها أثر ولا سبب.

والآن السبب يُقال في سطر الحوار نفسه (فلا يُغلق ما اختاره المستخدم)،
و``ValueError`` يبقى كما كان: رفضٌ بكلمات المستخدم في السطر نفسه.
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
    for index in range(2):
        path = root / "Data" / "a" / f"2026-05-0{index + 1}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 48), (index * 40, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, page, library


def press_save(app, page: FakePage) -> str:
    """يفتح حوار الربط ويضغط زرّه، ويعيد سطر الخطأ من الحوار."""
    app._open_link_dialog(app.library.all_entries()[0])
    dialog = page.dialogs[-1]
    save = next(
        action for action in dialog.actions if isinstance(action, ft.FilledButton)
    )
    save.on_click(None)  # لا استثناء يخرج إلى المعالج
    return error_line(dialog)


def error_line(dialog: ft.AlertDialog) -> str:
    for node in walk(dialog):
        if isinstance(node, ft.Text) and node.color in ("#B91C1C", "#991B1B", "#DC2626"):
            return node.value
    return ""


def walk(control):
    found, stack = [], [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_a_locked_index_is_said_in_the_dialog(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.link_duplicates = locked  # type: ignore[method-assign]
        line = press_save(app, page)

        assert "مشغول" in line, line
        assert "database is locked" not in line, line
    finally:
        library.close()


def test_a_full_disk_is_said_in_the_dialog(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        library.link_duplicates = full  # type: ignore[method-assign]
        line = press_save(app, page)

        assert "القرص ممتلئ" in line, line
        assert "No space left" not in line, line
    finally:
        library.close()
