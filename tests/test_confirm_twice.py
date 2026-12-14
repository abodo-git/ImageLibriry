"""قاعدة: سؤال واحد يعني تنفيذاً واحداً.

نقرة مزدوجة على زرّ التأكيد تُنادي المعالج مرتين قبل أن يُغلق الحوار. الأول
ينفّذ، والثاني كان ينفّذ ثانياً: يُعلن «حُذفت نهائياً» عن صورة حُذفت للتوّ، أو
«حُذف نهائياً: لا صور» عن سلة فرغت للتوّ. والنتيجة واحدة والكلمة مرتين.

القياس على عدد الرسائل لا على النصّ وحده: رسالتان متطابقتان بعد نقرة واحدة
تقرآن للمستخدم كفعلين.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library


def build(tmp_path: Path, photos: int = 2):
    root = tmp_path / "lib"
    for index in range(photos):
        path = root / "Data" / "a" / f"2026-05-0{index + 1}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 30), (index * 90 + 20, 40, 60)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return app, page, library


def walk(control) -> list:
    found, stack = [], [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attribute in ("content", "controls", "actions"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def row_button(dialog, name: str, label: str) -> ft.TextButton:
    for node in walk(dialog):
        if isinstance(node, ft.Row):
            texts = [child.value for child in node.controls if isinstance(child, ft.Text)]
            if name in texts:
                for child in node.controls:
                    if isinstance(child, ft.TextButton) and child.content == label:
                        return child
    raise AssertionError(f"لا زرّ «{label}» في صفّ «{name}»")


def filled_button(dialog) -> ft.FilledButton:
    for action in dialog.actions:
        if isinstance(action, ft.FilledButton):
            return action
    raise AssertionError("الحوار بلا زرّ رئيسي")


def snacks(page) -> list[str]:
    return [
        dialog.content.value
        for dialog in page.dialogs
        if isinstance(dialog, ft.SnackBar)
    ]


def test_a_double_click_purges_once_and_says_it_once(tmp_path: Path) -> None:
    app, page, library = build(tmp_path, photos=1)
    try:
        for entry in library.all_entries():
            library.trash(entry)
        victim = library.trashed_entries()[0]

        app._trash_dialog()
        row_button(page.dialogs[-1], victim.name, "حذف نهائي").on_click(None)
        confirm = filled_button(page.dialogs[-1])
        confirm.on_click(None)
        confirm.on_click(None)  # النقرة الثانية قبل أن يُغلق الحوار

        assert library.count("trashed") == 0
        said = [text for text in snacks(page) if "حُذفت نهائياً" in text]
        assert len(said) == 1, f"قيل الحذف {len(said)} مرات: {said}"
        # والسلة المعروضة بعد الحذف ما زالت معروضة، لا أُغلقت بنقرة زائدة.
        assert isinstance(page.dialogs[-1], ft.AlertDialog)
        assert "السلة (0)" in page.dialogs[-1].title.value
    finally:
        app.thumbs.stop()
        library.close()


def test_a_double_click_empties_once_and_says_it_once(tmp_path: Path) -> None:
    app, page, library = build(tmp_path, photos=2)
    try:
        for entry in library.all_entries():
            library.trash(entry)
        app._trash_dialog()
        filled_button(page.dialogs[-1]).on_click(None)  # «إفراغ السلة»
        confirm = filled_button(page.dialogs[-1])
        confirm.on_click(None)
        confirm.on_click(None)

        assert library.count("trashed") == 0
        said = [text for text in snacks(page) if "حُذف" in text and "نهائياً" in text]
        assert len(said) == 1, f"قيل الإفراغ {len(said)} مرات: {said}"
        assert not any("لا صور" in text for text in snacks(page)), (
            "أُعلن حذف لا صور بعد أن فرغت السلة"
        )
    finally:
        app.thumbs.stop()
        library.close()
