"""قاعدة: الزرّ الذي يحذف نهائياً يقول ذلك على نفسه.

حوار الحذف فيه مربّع «حذف نهائي من المكتبة»، والزرّ كان يقول «حذف» في الحالتين:
حذف إلى السلة (يُرجع) وحذف لا رجعة فيه. والاسم نفسه على نتيجتين يعني أن من
يقرأ الزرّ لا يعرف أيّهما سيقع — والتلميح لا يُقرأ في لحظة الضغط.

ويُقاس أيضاً أن الحوار يسمّي صورته: «حذف نهائي» بلا اسم تُقرأ على أيّ صورة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library


def build(tmp_path: Path):
    path = tmp_path / "lib" / "Data" / "a" / "2026-05-01_101010.jpg"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (40, 30), (20, 40, 60)).save(path)
    library = Library(root=tmp_path / "lib", scan_now=True)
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


def test_the_delete_button_says_whether_it_is_permanent(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        entry = library.all_entries()[0]
        app._delete_dialog(entry)
        dialog = page.dialogs[-1]
        assert isinstance(dialog, ft.AlertDialog)

        body = " ".join(
            node.value for node in walk(dialog) if isinstance(node, ft.Text) and node.value
        )
        assert entry.name in body, f"الحوار لا يسمّي الصورة: {body}"

        checkbox = next(node for node in walk(dialog) if isinstance(node, ft.Checkbox))
        button = next(node for node in walk(dialog) if isinstance(node, ft.FilledButton))
        assert button.content == "حذف", button.content

        checkbox.value = True
        checkbox.on_change(None)
        assert button.content == "حذف نهائياً", (
            "المربّع مختار والزرّ يقول «حذف»، فلا يُعرف أن الفعل لا رجعة فيه"
        )

        checkbox.value = False
        checkbox.on_change(None)
        assert button.content == "حذف", button.content
    finally:
        app.thumbs.stop()
        library.close()
