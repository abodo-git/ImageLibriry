"""قاعدة: إعادة فحص المجلد المفتوح تجري في خيط، وتقول فشلها.

قيس قبل الإصلاح (06:49): `_reload_library` على المجلد نفسه تنادي
``library.scan()`` مباشرة — ``dialogs_open_during_scan=[0]`` أي بلا حوار
تقدّم أصلاً — وخطأ الفهرس يخرج من المعالج كما هو
(``OperationalError: database is locked``) بلا كلمة. والحوار كان قد أُغلق قبل
النداء، فيبقى المستخدم على شاشة لا تقول شيئاً.

وقيس بعده: النداء يمرّ على ``page.run_thread`` بحوار تقدّم مفتوح
(``dialogs_open_during_scan=[1]``)، والفشل يُقال بكلمات المستخدم.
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


class RecordingPage(FakePage):
    """صفحة تذكّر أن العمل أُرسل إلى خيط، وتنفّذه فوراً كما تفعل صفحة الاختبار."""

    def __init__(self) -> None:
        super().__init__()
        self.thread_calls = 0
        self.in_thread = False

    def run_thread(self, handler, *args, **kwargs):
        self.thread_calls += 1
        self.in_thread = True
        try:
            return handler(*args, **kwargs)
        finally:
            self.in_thread = False


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def build(tmp_path: Path):
    root = tmp_path / "lib"
    for index in range(3):
        path = root / "Data" / "d" / f"2026-05-01_{index:06d}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (32, 24), (index * 40, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = RecordingPage()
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


def test_the_rescan_runs_through_the_page_thread_with_a_progress_dialog(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    seen: list[tuple[bool, int]] = []
    real_scan = library.scan
    try:
        def scan_in_thread(*args, **kwargs):
            seen.append((page.in_thread, len(app._open_dialogs)))
            return real_scan(*args, **kwargs)

        library.scan = scan_in_thread  # type: ignore[method-assign]
        app._reload_library(library.root)

        # صفحة الاختبار تنفّذ الخيط فوراً، فالمقيس أن النداء جاء من داخله
        # وبحوار تقدّم مفتوح — لا أن الخيط انتهى.
        assert page.thread_calls >= 1, page.thread_calls
        assert seen == [(True, 1)], seen
        assert app._open_dialogs == [], app._open_dialogs
        assert said(page), "لم يُقل ما جرى في الفحص"
    finally:
        library.close()


def test_a_locked_index_in_the_rescan_is_said_and_nothing_is_left_open(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    try:
        def locked(*args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        library.scan = locked  # type: ignore[method-assign]
        # لا استثناء يخرج من المعالج: السطر نفسه الذي يفعله الزرّ.
        app._reload_library(library.root)

        assert app._open_dialogs == [], app._open_dialogs
        line = said(page)
        assert line, "لم تُقل كلمة عن الفشل"
        assert "database is locked" not in line, line
        assert "مشغول" in line, line
    finally:
        library.close()
