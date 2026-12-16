"""السلة الفارغة تقول شيئاً واحداً، وزرّها يقول لماذا لم يفعل.

قيس (06:35) بجرد الأزرار (`tools/writable_inventory.py`): حوار السلة على مكتبة
سلة فارغة كان يقول جملتين تتناقضان في نافذة واحدة — «السلة فارغة. ما تحذفه من
المكتبة يصل إلى هنا…» ثم «الصور هنا خارج المكتبة ولم تُحذف من القرص بعد.» —
والثانية عن صور لا وجود لها. وزرّ «إفراغ السلة (0)» يُضغط فيقع لا شيء ولا
يُقال شيء، فيبدو معطلاً.

الأولى تُصلح بحذف سطر المقدمة حين لا صفوف، والثانية بجملة تقول إن السلة فارغة.
والحارس يقيس النصّ المعروض فعلاً في الحوار، لا وجود نصّ في الشيفرة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import walk_controls


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path, trashed: int = 0):
    for index in range(2):
        path = tmp_path / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (30, 90, 160 + index)).save(path)
    library = Library(root=tmp_path)
    if trashed:
        for entry in list(library.all_entries())[:trashed]:
            library.trash(entry)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    said: list[str] = []
    app._toast = lambda text, error=False: said.append(text)
    app._error = lambda text: said.append(text)
    return app, library, page, said


def dialog_texts(dialog) -> list[str]:
    return [
        getattr(node, "value", "")
        for node in walk_controls(dialog)
        if isinstance(getattr(node, "value", ""), str) and getattr(node, "value", "")
    ]


def empty_button(dialog):
    return next(
        control
        for control in walk_controls(dialog)
        if getattr(control, "on_click", None)
        and isinstance(getattr(control, "content", None), str)
        and control.content.startswith("إفراغ السلة")
    )


def test_an_empty_trash_does_not_say_the_photos_are_outside_the_library(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page, said = build(tmp_path)
    try:
        app._show_trash_dialog()
        texts = dialog_texts(page.dialogs[-1])
        assert any("السلة فارغة" in text for text in texts), texts
        assert not any("خارج المكتبة" in text for text in texts), (
            f"سطر عن صور لا وجود لها: {texts}"
        )
    finally:
        library.close()


def test_a_full_trash_still_says_where_the_photos_are(
    tmp_path: Path, monkeypatch
) -> None:
    """الضابط الآخر: السلة غير الفارغة تُبقي سطرها، فالحذف ليس حذفاً أعمى."""
    app, library, page, said = build(tmp_path, trashed=1)
    try:
        app._show_trash_dialog()
        texts = dialog_texts(page.dialogs[-1])
        assert any("خارج المكتبة" in text for text in texts), texts
        assert not any("السلة فارغة" in text for text in texts), texts
    finally:
        library.close()


def test_pressing_empty_trash_with_nothing_in_it_says_so(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page, said = build(tmp_path)
    try:
        app._show_trash_dialog()
        before = len(page.dialogs)
        empty_button(page.dialogs[-1]).on_click(None)
        assert said and "السلة فارغة" in said[0], said
        # ولا سؤال تأكيد عن صفر صور: الحوار نفسه لم يُستبدل بتأكيد.
        confirmations = [
            dialog
            for dialog in page.dialogs[before:]
            if isinstance(dialog, ft.AlertDialog)
        ]
        assert not confirmations, "فُتح سؤال تأكيد عن سلة فارغة"
    finally:
        library.close()
