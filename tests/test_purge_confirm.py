"""قاعدة: الحذف النهائي لصورة واحدة يُسأل عنه، والسؤال يسمّي الصورة.

إفراغ السلة كلها كان يُسأل عنه مرتين، وحذف صورة واحدة من صفّها كان يقع بنقرة
واحدة بلا سؤال — الزرّ الأصغر أقلّ سؤالاً من الأكبر، والحذف فيه كالحذف فيه،
ولا رجعة في الاثنين.

والسؤال نفسه يُقاس: نصّه يحمل اسم الصورة (وملفها)، لأن «حذف نهائي» وحدها
تُقرأ على أيّ صورة كانت. والتأكيد يحذف تلك وحدها: جارتها في السلة تبقى ببايتاتها.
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


def dialog_text(dialog) -> str:
    return " ".join(
        node.value for node in walk(dialog) if isinstance(node, ft.Text) and node.value
    )


def filled_button(dialog) -> ft.FilledButton:
    for action in dialog.actions:
        if isinstance(action, ft.FilledButton):
            return action
    raise AssertionError("الحوار بلا زرّ رئيسي")


def trash_all(library: Library):
    for entry in library.all_entries():
        library.trash(entry)
    return library.trashed_entries()


def test_the_purge_asks_first_and_the_question_names_the_photo(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    try:
        trashed = trash_all(library)
        victim = trashed[1]
        files = [entry.path for entry in trashed]
        assert all(path.exists() for path in files)

        app._trash_dialog()
        row_button(page.dialogs[-1], victim.name, "حذف نهائي").on_click(None)

        confirm = page.dialogs[-1]
        assert isinstance(confirm, ft.AlertDialog), confirm
        assert confirm.title.value == "حذف نهائي"
        said = dialog_text(confirm)
        assert victim.name in said, f"التأكيد لا يسمّي الصورة: {said}"
        assert Path(victim.rel_path).name in said, f"اسم الملف ليس في التأكيد: {said}"
        assert "لا يمكن التراجع" in said, said
        # ولم يُحذف شيء بعد السؤال.
        assert all(path.exists() for path in files), "حُذف قبل أن يُسأل"
        assert library.count("trashed") == 2
    finally:
        app.thumbs.stop()
        library.close()


def test_confirming_deletes_that_photo_and_leaves_its_neighbour(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    try:
        trashed = trash_all(library)
        victim = trashed[1]
        neighbour = trashed[0]
        victim_bytes = victim.path.read_bytes()
        neighbour_bytes = neighbour.path.read_bytes()
        victim_path = victim.path
        neighbour_path = neighbour.path

        app._trash_dialog()
        row_button(page.dialogs[-1], victim.name, "حذف نهائي").on_click(None)
        filled_button(page.dialogs[-1]).on_click(None)

        assert not victim_path.exists(), "قيل «حُذف نهائياً» والملف ما زال هناك"
        assert neighbour_path.exists(), "حُذفت جارتها معها"
        assert neighbour_path.read_bytes() == neighbour_bytes
        assert victim_bytes  # الملف كان له محتوى قبل الحذف
        remaining = library.trashed_entries()
        assert [entry.rel_path for entry in remaining] == [neighbour.rel_path]
    finally:
        app.thumbs.stop()
        library.close()


def test_cancelling_the_question_deletes_nothing(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        trashed = trash_all(library)
        victim = trashed[1]
        files = [entry.path for entry in trashed]

        app._trash_dialog()
        row_button(page.dialogs[-1], victim.name, "حذف نهائي").on_click(None)
        cancel = [
            action
            for action in page.dialogs[-1].actions
            if isinstance(action, ft.TextButton) and action.content == "إلغاء"
        ][0]
        cancel.on_click(None)

        assert all(path.exists() for path in files)
        assert library.count("trashed") == 2
        # وعادت السلة معروضة، فلا يبقى المستخدم على شاشة فارغة.
        assert isinstance(page.dialogs[-1], ft.AlertDialog)
        assert "السلة (2)" in page.dialogs[-1].title.value
    finally:
        app.thumbs.stop()
        library.close()
