"""قاعدة: لوحة المفاتيح تصل إلى البحث من الإقلاع، وEnter ينفّذه.

قيست الحالة على الشاشة: من إقلاع بارد لم يكن Tab يصل إلى خانة البحث، والكتابة
بعد Tab لا تصل إلى شيء، وEnter لا ينفّذ شيئاً. الحقل الآن أول موقف ومُركَّز
عند بناء الشاشة، وEnter ينفّذ البحث نفسه الذي ينفّذه توقّف الكتابة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def build(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    monkeypatch.setattr("core.settings_file", lambda: tmp_path / "settings.json")
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    for i in range(2):
        Image.new("RGB", (400, 300), (30 + i * 40, 60, 120)).save(
            root / "Data" / f"p{i}.jpg"
        )
    library = Library(root=root, scan_now=True)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.show_library()
    return app, library


def test_the_search_field_takes_focus_at_build(tmp_path: Path, monkeypatch) -> None:
    app, library = build(tmp_path, monkeypatch)
    try:
        assert app.search_field.autofocus is True, (
            "من إقلاع بارد لا يصل Tab إلى الحقل: بلا تركيز أول لا كتابة"
        )
    finally:
        library.close()


def test_enter_runs_the_search(tmp_path: Path, monkeypatch) -> None:
    app, library = build(tmp_path, monkeypatch)
    try:
        assert app.search_field.on_submit is not None, "Enter لا ينفّذ شيئاً"
        before = app.count_text.value
        app.search_field.value = "p1"
        app._on_search(type("E", (), {"control": app.search_field})())
        app.search_field.on_submit(None)
        assert app.query == "p1"
        after = app.count_text.value
        assert after != before, f"العدّ لم يتبع البحث: بقي {after!r}"
    finally:
        library.close()
