"""قاعدة: الفلتر الذي أخفى كل شيء يقول ذلك، لا ينسب الاختفاء إلى التصنيف.

«بلا مصغرة (لا صور)» كان يترك الشاشة تقول «لا شيء لعرضه في هذا العرض» وتنصح
باختيار «الكل»، و«الكل» مختار بالفعل. النصيحة الخاطئة تجعل المستخدم يبحث عن
سبب غير موجود بدل أن يطفئ المفتاح.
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
    while library.fill_missing_thumbs(50):
        pass
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.show_library()
    return app, library


def _texts(control, found=None):
    found = [] if found is None else found
    if isinstance(control, ft.Text) and control.value:
        found.append(control.value)
    for child in getattr(control, "controls", None) or []:
        _texts(child, found)
    content = getattr(control, "content", None)
    if content is not None:
        _texts(content, found)
    return found


def test_the_no_thumbnail_filter_explains_the_empty_screen(tmp_path: Path, monkeypatch) -> None:
    app, library = build(tmp_path, monkeypatch)
    try:
        assert library.count("ok") == 2
        app.no_thumb_only = True
        app.show_library(restore=False)
        shown = " ".join(_texts(app.root))
        assert "بلا مصغرة" in shown, f"الشاشة لا تذكر الفلتر الذي أخفى الصور: {shown[-200:]!r}"
        assert "لا شيء لعرضه في هذا العرض" not in shown, (
            "الشاشة ما زالت تنسب الاختفاء إلى التصنيف"
        )
    finally:
        library.close()
