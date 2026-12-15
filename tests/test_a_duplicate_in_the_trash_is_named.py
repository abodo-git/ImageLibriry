"""قاعدة: شريحة عضو في السلة تقول إنه في السلة.

قيس (16:09): صورتان مرتبطتان كتكرارين، إحداهما في السلة، ثم تُفتح التفاصيل على
الأخرى: الشاشة تقول «صور مكررة مرتبطة (2)» وفيها شريحتان، وشريحة السلة باسمها
وتاريخها ومصغرتها كأنها صورة حيّة — ولا كلمة تقول إنها في السلة. وشرط
``GONE_FILE`` لا يراها لأن ملفها موجود (في ``Trash``).

فالفحص يبني الشاشة ويقرأ الشرائح: الشريحة التي في السلة تحمل «في السلة»،
والحيّة لا تحملها.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def build(tmp_path: Path):
    root = tmp_path / "lib"
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    for name in ("p.jpg", "q.jpg"):
        Image.new("RGB", (64, 48), (10, 20, 30)).save(folder / name)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def texts(node, out: list[ft.Text]) -> list[ft.Text]:
    if isinstance(node, ft.Text):
        out.append(node)
    for attr in ("controls", "content", "actions"):
        value = getattr(node, attr, None)
        if isinstance(value, list):
            for item in value:
                texts(item, out)
        elif value is not None and not isinstance(value, str):
            texts(value, out)
    return out


def trash_notes(app) -> list[ft.Text]:
    return [item for item in texts(app.root.content, []) if item.value == "في السلة"]


def test_a_duplicate_in_the_trash_is_named(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    first = library.entries["a/p.jpg"]
    second = library.entries["a/q.jpg"]
    library.link_duplicates([first.rel_path, second.rel_path])
    library.trash(second)
    try:
        app.show_detail(first)

        notes = trash_notes(app)
        assert notes, "شريحة السلة لا تقول إنها في السلة"
        assert any(note.visible for note in notes), "النص موجود لكنه مخفي"
        assert len(notes) == 1, len(notes)
    finally:
        library.close()


def test_a_live_duplicate_does_not_carry_the_trash_note(tmp_path: Path) -> None:
    """الضابط: بلا سلة لا يظهر النص — وإلا صار سطراً ثابتاً لا يقول شيئاً."""
    app, library = build(tmp_path)
    first = library.entries["a/p.jpg"]
    second = library.entries["a/q.jpg"]
    library.link_duplicates([first.rel_path, second.rel_path])
    try:
        app.show_detail(first)

        notes = trash_notes(app)
        assert notes, "النص غير موجود أصلاً: الضابط لا يقيس شيئاً"
        assert not any(note.visible for note in notes), "النص ظهر لعضو حيّ"
    finally:
        library.close()
