"""قاعدة: مجلد فيه صور ولا Data فيه لا يُعرض كصفر صور.

العلّة: زر "مجلد المكتبة" يقبل أي مجلد، ثم يطلب `Data` داخله. من اختار مجلد
صوره حصل على "أنشئ المجلد" فقط: Data فارغ، وصفر صور، ومجلده يبدو كأن البرنامج
لم يره. الآن يُعدّ ما في المجلد ويُعرض استيراده.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
import ui.settings as settings_module
from core import Library


def make_image(path: Path, color=(30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 90), color).save(path)
    return path


def build(tmp_path: Path, photos: int):
    root = tmp_path / "Pictures"
    for index in range(photos):
        make_image(root / "2026" / f"p{index}.jpg", (index * 30, 60, 90))
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.show_library()
    return app, library, root


def dialog_labels(app) -> str:
    labels: list[str] = []
    stack = [app.page.dialogs[-1]]
    while stack:
        node = stack.pop()
        for attr_name in ("text", "content"):
            value = getattr(node, attr_name, None)
            if isinstance(value, str):
                labels.append(value)
        for attr in ("actions", "content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(labels)


def test_the_folder_offers_to_import_the_photos_it_holds(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    app, library, _root = build(tmp_path, 4)
    try:
        assert library.data_available is False
        app.open_library_dialog()
        assert "استيراد صور هذا المجلد" in dialog_labels(app)
    finally:
        app.thumbs.stop()
        library.close()


def test_importing_them_fills_the_library(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    app, library, root = build(tmp_path, 4)
    try:
        app.open_library_dialog()
        app._import_root_photos(None)
        assert library.data_available is True
        assert library.count("ok") == 4
        assert app._loaded == 4
        assert (root / "Data").is_dir()
    finally:
        app.thumbs.stop()
        library.close()


def test_an_empty_folder_offers_no_import(tmp_path: Path, monkeypatch) -> None:
    """الحارس يقرأ العدد فعلاً: مجلد بلا صور لا يعرض زر الاستيراد."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    app, library, _root = build(tmp_path, 4)
    try:
        monkeypatch.setattr(settings_module, "count_images_in", lambda folder: 0)
        app.open_library_dialog()
        labels = dialog_labels(app)
        assert "استيراد صور هذا المجلد" not in labels, labels
        assert "إنشاء المجلد" in labels, labels
    finally:
        app.thumbs.stop()
        library.close()
