"""شاشة التفاصيل تقول إن ملف الصورة غائب، لا تعرض مصغرة قديمة بلا كلمة.

قيس قبل الإصلاح: حُذف ملف من Data بلا مسح، ثم فُتحت شاشة تفاصيله — أربعة عشر
نصاً، ولا واحد يذكر أن الملف ليس في مكانه: مصغرة قديمة، ومسار، وتاريخ، وأزرار
تصدير وقصّ ونقل ستفشل كلها. والبطاقة في الشبكة صارت تقول «ملفها غائب»؛ فمن
ضغطها يجد شاشة لا تقول شيئاً.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library

GONE_LINE = "ملفها غائب من القرص"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda: None)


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
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None


def visible_texts(control) -> list[str]:
    """النصوص الظاهرة فقط: سطر مخفي لا يقوله شيء."""
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value and getattr(node, "visible", True):
            found.append(node.value)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def library_with_two(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    for index in (1, 2):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (160, 120), (index * 60, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def test_the_detail_of_a_vanished_file_says_so_and_a_present_one_does_not(
    tmp_path: Path,
) -> None:
    library = library_with_two(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        gone = library.entries["a/p1.jpg"]
        here = library.entries["a/p2.jpg"]

        app.show_detail(here)
        said = visible_texts(page.added)
        assert not any(GONE_LINE in text for text in said), said

        gone.path.unlink()
        app.show_detail(gone)
        said = visible_texts(page.added)
        assert any(GONE_LINE in text for text in said), said
        line = next(text for text in said if GONE_LINE in text)
        # والمعنى معه: ما بقي محفوظ، وما لا يمكن فعله الآن.
        assert "الاسم والتاريخ" in line, line
        assert "لا تُصدَّر" in line or "لا تُعرض" in line, line
    finally:
        library.close()
