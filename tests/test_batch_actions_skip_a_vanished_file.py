"""الدفعة تتخطّى صورة ذهب ملفها وتقول ذلك، بدل أن «تنجح» عليها أو تفشل بصيغ.

قيس قبل الإصلاح: محدَّد فيه ثلاث صور، واحدة ملفها ذهب —
- «تدوير المحدد» قال **«دُوّرت 3 صور»**، وهو يعدّ صورة ليست على القرص: التدوير
  يُحفظ في الفهرس، فالصفّ يدّعي عملاً على ملف غائب.
- «تصدير المحدد» قال «تعذّرت صورة واحدة: p3 — اختفى الملف أو المجلد»، وهي صيغة
  ثانية للسبب نفسه.

الآن: الفعل يقع على ما في مكانه، والسطر يقول «وتُخطّي صورة واحدة: ملفها غائب
من القرص» — نفس جملة البطاقة وشاشة التفاصيل.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image, ImageDraw

import main as app_module
from core import Library
from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class FakePage:
    def __init__(self) -> None:
        self.added = None
        self.dialogs: list[object] = []
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = type(
            "W",
            (),
            {"width": 1200, "height": 850, "min_width": 920, "min_height": 640},
        )()
        self.services = type("S", (), {})()

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        dialog.open = True
        self.dialogs.append(dialog)

    def pop_dialog(self):
        for dialog in reversed(self.dialogs):
            if getattr(dialog, "open", False):
                dialog.open = False
                return dialog
        return None

    def run_thread(self, handler, *args, **kwargs) -> None:
        handler(*args, **kwargs)  # بلا خيوط: العمل في المكان، والقياس مباشر


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            found.append(node.value)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def library_with_three(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    for index in (1, 2, 3):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = Image.new("RGB", (160, 120), (index * 60, 20, 30))
        ImageDraw.Draw(picture).rectangle([0, 0, 40, 30], fill=(250, 250, 250))
        picture.save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.fill_missing_colours()
    return library


def build(tmp_path: Path):
    library = library_with_three(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    return app, page, library


def select_all(app, library) -> None:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app.select_mode = True


def test_rotation_skips_the_gone_file_and_says_so(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        gone = library.entries["a/p1.jpg"]
        gone.path.unlink()
        select_all(app, library)

        app._batch_rotate(None)
        said = " ".join(texts(page.dialogs[-1]))
        assert "دُوّرت صورتان" in said, said
        assert GONE_FILE in said, said
        assert "3 صور" not in said, said
        # والصورة الغائبة لم تُدوَّر: لا عمل يُدّعى على ملف ليس هناك.
        assert library.entries["a/p1.jpg"].rotate == 0
        assert library.entries["a/p2.jpg"].rotate == 1
    finally:
        library.close()


def test_export_skips_the_gone_file_and_says_so(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        gone = library.entries["a/p1.jpg"]
        gone.path.unlink()
        select_all(app, library)

        app._batch_export(None)
        said = " ".join(texts(page.dialogs[-1]))
        assert "صُدّرت صورتان" in said, said
        assert GONE_FILE in said, said
        assert "اختفى الملف أو المجلد" not in said, said
    finally:
        library.close()


def test_the_trash_skips_the_gone_file_and_says_so(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        gone = library.entries["a/p1.jpg"]
        gone.path.unlink()
        select_all(app, library)

        app._batch_delete(None)
        dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))
        def label(control) -> str:
            content = getattr(control, "content", None)
            return content if isinstance(content, str) else getattr(content, "value", "")

        confirm = next(control for control in dialog.actions if label(control) == "حذف")
        confirm.on_click(None)
        said = " ".join(texts(page.dialogs[-1]))
        assert "نُقلت صورتان" in said, said
        assert GONE_FILE in said, said
    finally:
        library.close()
