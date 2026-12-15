"""قاعدة: زرّ «صحّح» في تصحيح تاريخ المحدَّد لا يفشل بصمت.

قيس قبل الإصلاح (06:55): الحوار يُغلق قبل النداء، ثم ``correct_dates`` بلا
حارس — فخطأ الفهرس (``OperationalError: database is locked``) أو قرص ممتلئ
يخرج من المعالج، والحوار مغلق أصلاً، فلا رسالة ولا أثر: الصور كما هي، والزرّ
يبدو كأنه لم يُضغط.

والآن السبب يُقال بكلمات المستخدم، والتحديد يبقى ليُعاد، والقائمة تُحدَّث لأن
ما صُحّح قبل الخطأ وقع فعلاً.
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
        path = root / "Data" / "d" / f"2026-05-01_1010{index}0.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (32, 24), (index * 40, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app.select_mode = True
    return app, page, library


def press_save(app, page: FakePage) -> None:
    app._batch_date_dialog(None)
    dialog = next(item for item in page.dialogs if isinstance(item, ft.AlertDialog))
    save = next(
        action for action in dialog.actions if isinstance(action, ft.FilledButton)
    )
    save.on_click(None)  # لا استثناء يخرج من المعالج


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_locked_index_is_said_and_the_selection_stays(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.correct_dates = locked  # type: ignore[method-assign]
        press_save(app, page)

        line = said(page)
        assert line, "لم تُقل كلمة عن الفشل"
        assert "مشغول" in line, line
        assert "database is locked" not in line, line
        assert app._open_dialogs == [], app._open_dialogs
        # التحديد باقٍ: يُعاد بعد زوال السبب بلا إعادة اختيار.
        assert app.selected, "ضاع التحديد فوجب على المستخدم أن يختار من جديد"
    finally:
        library.close()


def test_a_full_disk_is_said(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        library.correct_dates = full  # type: ignore[method-assign]
        press_save(app, page)

        line = said(page)
        assert "القرص ممتلئ" in line, line
        assert "No space left" not in line, line
    finally:
        library.close()
