"""قاعدة: زرّ «حفظ ومتابعة» لا يفشل بصمت.

قيس قبل الإصلاح (05:58): `add_image` يرفع (قرص ممتلئ، أو اسم مشغول) كان
الاستثناء يخرج من معالج الزرّ: لا رسالة، ولا شيء يقع، والنموذج كما هو — فيبدو
الزرّ معطّلاً، والنافذة بلا console لا يُقرأ فيها أثر الخطأ.

والمقيس: السبب يُقال بكلمات المستخدم، والنموذج يبقى بما كتبه ليصلح ويعيد.
"""

from __future__ import annotations

import datetime as dt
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


def walk(control):
    found = []
    stack = [control]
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


def open_form(tmp_path: Path):
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    source = tmp_path / "outside" / "p.jpg"
    source.parent.mkdir(parents=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    app.show_add_form(source, dt.datetime(2026, 5, 1, 10, 10), "name")
    save = [node for node in walk(app.root.content) if isinstance(node, ft.FilledButton)][-1]
    return app, page, library, save


def said(page) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_full_disk_is_said_and_the_form_stays(tmp_path: Path) -> None:
    app, page, library, save = open_form(tmp_path)
    try:
        def boom(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        library.add_image = boom  # type: ignore[method-assign]
        save.on_click(None)  # لا استثناء يخرج من معالج الزرّ

        line = said(page)
        assert "القرص ممتلئ" in line, line
        assert "No space left" not in line, line
        # والنموذج ما زال على الشاشة: ما كتبه المستخدم لم يذهب.
        assert any(
            isinstance(node, ft.TextField) for node in walk(app.root.content)
        ), "أُغلقت الشاشة وفقد ما كتبه"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_locked_index_is_said_in_user_words(tmp_path: Path) -> None:
    """فشل الفهرس لا يخرج نصّه الإنجليزي إلى المستخدم، ويُقال."""
    app, page, library, save = open_form(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.add_image = locked  # type: ignore[method-assign]
        save.on_click(None)

        line = said(page)
        assert line, "لم تُقل كلمة"
        assert "database is locked" not in line, line
        assert any(
            isinstance(node, ft.TextField) for node in walk(app.root.content)
        ), "أُغلقت الشاشة وفقد ما كتبه"
    finally:
        app.thumbs.stop()
        library.close()
