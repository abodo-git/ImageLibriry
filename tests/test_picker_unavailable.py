"""حين لا تفتح نافذة الاختيار: الرسالة في مكانها، والبديل يعمل فعلاً.

الرسالة العابرة تختفي قبل أن تُقرأ، والزرّ الذي لا يفعل شيئاً يُقرأ كعطل.
والبديل المذكور في الرسالة يجب أن يعمل بلا نافذة اختيار، وإلا صار وعداً
كاذباً: هنا يُقاس البديل نفسه، لا نصّ الرسالة وحده.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


class BrokenPicker:
    """منتقي لا يفتح: كل نداء يرفع، كما في بيئة بلا نافذة اختيار."""

    async def pick_files(self, **_kwargs):
        raise RuntimeError("no portal")

    async def get_directory_path(self, **_kwargs):
        raise RuntimeError("no portal")


def make_image(path: Path, color=(40, 90, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 200), color).save(path)
    return path


def build(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    make_image(tmp_path / "Data" / "01-Dec-2026" / "2026-12-01_022624.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.file_picker = BrokenPicker()
    app.show_library()
    return app, library, page


def walk(control):
    stack = [control]
    while stack:
        item = stack.pop()
        yield item
        for attr in ("controls", "content", "actions"):
            child = getattr(item, attr, None)
            if isinstance(child, list):
                stack.extend(c for c in child if isinstance(c, ft.Control))
            elif isinstance(child, ft.Control):
                stack.append(child)


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        item = stack.pop()
        value = getattr(item, "value", None)
        if isinstance(value, str):
            found.append(value)
        for attr in ("controls", "content", "actions"):
            child = getattr(item, attr, None)
            if isinstance(child, list):
                stack.extend(c for c in child if isinstance(c, ft.Control))
            elif isinstance(child, ft.Control):
                stack.append(child)
    return found


def last_dialog_text(page) -> str:
    dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
    assert dialogs, "لم يُعرض أي حوار"
    return " | ".join(texts(dialogs[-1]))


def test_add_photos_opens_a_path_field_instead_of_a_dead_end(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        asyncio.run(app._on_add(None))
        message = last_dialog_text(page)
        assert "لا توفّر نافذة اختيار" in message, message
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        fields = [c for c in walk(dialogs[-1]) if isinstance(c, ft.TextField)]
        assert fields, "الحوار بلا حقل مسار: رسالة بلا طريق"
    finally:
        app.thumbs.stop()
        library.close()


def test_export_without_a_chooser_still_writes_beside_the_photo(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        said: list[str] = []
        app._toast = lambda text: said.append(text)
        app._error = lambda text: said.append(text)
        entry = next(iter(library.entries.values()))
        before = set(tmp_path.rglob("*.jpg"))
        app._export(entry, None)
        assert said and "تم التصدير" in said[0], said
        after = set(tmp_path.rglob("*.jpg"))
        assert after - before, "لم تُكتب نسخة مصدَّرة"
    finally:
        app.thumbs.stop()
        library.close()


def test_the_library_folder_chooser_failure_leaves_the_path_field(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        asyncio.run(app._pick_library_folder(None))
        message = last_dialog_text(page)
        assert "لم تُفتح نافذة اختيار المجلدات" in message, message
        assert "استخدم هذا المسار" in message, message
    finally:
        app.thumbs.stop()
        library.close()


def test_a_typed_path_is_accepted_and_used(tmp_path: Path, monkeypatch) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    other = tmp_path.parent / (tmp_path.name + "-other")
    make_image(other / "Data" / "05-Dec-2026" / "2026-12-05_022624.jpg", (10, 20, 30))
    try:
        field = ft.TextField(value=str(other))
        app._use_library_path(field)
        assert app.library.root == other, app.library.root
        shown = {card.data for card in app.grid.controls}
        assert "05-Dec-2026/2026-12-05_022624.jpg" in shown, shown
    finally:
        app.thumbs.stop()
        app.library.close()
        library.close()


def test_a_typed_path_that_does_not_exist_is_refused_in_place(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        before = len(page.dialogs)
        field = ft.TextField(value=str(tmp_path / "لا-يوجد"))
        app._use_library_path(field)
        assert field.error == "لا يوجد مجلد بهذا المسار"
        assert len(page.dialogs) == before, "الحوار أُغلق على مسار غير موجود"
        assert app.library.root == tmp_path
    finally:
        app.thumbs.stop()
        library.close()
