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


GONE = "ملفها غائب من القرص"


def test_the_three_actions_say_the_same_sentence_and_are_blocked_first(
    tmp_path: Path,
) -> None:
    """التصدير والنقل والقصّ: جملة واحدة، والفعل يُمنع قبل الضغط لا بعده."""
    library = library_with_two(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        gone = library.entries["a/p1.jpg"]
        gone.path.unlink()

        # (1) الأزرار معطّلة قبل الضغط، وتلميحها يقول السبب.
        app.show_detail(gone)
        buttons = _buttons(page.added)
        for label in ("قص المصغرة", "نقل إلى تصنيف", "تصدير", "تصدير إلى مجلد"):
            button = next(b for b in buttons if _label(b) == label)
            assert button.disabled is True, label
            assert button.tooltip == GONE, (label, button.tooltip)
        # وما يقع على الفهرس وحده يبقى يعمل: التسمية والحذف.
        for label in ("إعادة تسمية", "حذف"):
            button = next(b for b in buttons if _label(b) == label)
            assert button.disabled is not True, label

        # (2) والطريق المباشر (طابور أو نداء) يقول الجملة نفسها قبل أن يفشل.
        page.dialogs.clear()
        app._export(gone, None)
        said = visible_texts(page.dialogs[-1])
        assert any(GONE in text and "التصدير" in text for text in said), said

        page.dialogs.clear()
        app.open_single_crop(gone, return_to_detail=True)
        said = visible_texts(page.dialogs[-1])
        assert any(GONE in text and "القص" in text for text in said), said

        page.dialogs.clear()
        app._move_dialog(gone)
        said = visible_texts(page.dialogs[-1])
        assert any(GONE in text and "النقل" in text for text in said), said
    finally:
        library.close()


def _buttons(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, (ft.FilledButton, ft.OutlinedButton, ft.TextButton)):
            found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def _label(button) -> str:
    content = getattr(button, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, ft.Text):
        return content.value
    return ""
