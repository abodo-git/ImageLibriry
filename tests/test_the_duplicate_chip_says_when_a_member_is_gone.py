"""شريحة النسخة المكررة تقول إن ملف العضو غائب، لا تعرضه كأنه موجود.

البطاقة في الشبكة تقولها، وشاشة التفاصيل تقولها، وبقيت الشريحة التي تمثّل
العضو داخل قسم «التكرار» تعرض اسماً وتاريخاً وصورة مصغّرة بلا كلمة — وهي أول
ما يُرى عن تلك الصورة في هذا القسم.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def visible_texts(control) -> list[str]:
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


def library_with_two_copies(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("a.jpg", "b.jpg"):
        Image.new("RGB", (160, 120), (40, 90, 140)).save(folder / name)
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.link_duplicates(["d/a.jpg", "d/b.jpg"])
    return library


def test_the_chip_of_a_gone_member_says_so_and_a_present_one_does_not(
    tmp_path: Path,
) -> None:
    library = library_with_two_copies(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        keeper = library.entries["d/a.jpg"]
        other = library.entries["d/b.jpg"]

        app.show_detail(keeper)
        said = visible_texts(page.added)
        assert not any(GONE_FILE in text for text in said), said

        other.path.unlink()
        app.show_detail(keeper)
        said = visible_texts(page.added)
        assert any(GONE_FILE in text for text in said), said
    finally:
        library.close()
