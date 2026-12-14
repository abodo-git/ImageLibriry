"""الإضافة الواحدة تُسجّل مصدر التاريخ الذي جاء منه، لا مصدر الاسم الذي تكتبه.

`add_image` كان يكتب `date_source="name"` دائماً، بحجّة أن اسم الملف يُبنى من
هذا التاريخ. وهذا سؤال آخر: بناء الاسم من التاريخ لا يجعل التاريخ مقروءاً من
الاسم. فصورة اسمها بلا تاريخ - تاريخها المقترح وقت ملفها - كانت تُسجَّل
«مقروءاً من الاسم»، واسمها في المكتبة كتبه البرنامج من ذلك التاريخ نفسه.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def _photo(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), (30, 90, 160)).save(path, quality=92)
    return path


def _walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def _fields(app) -> tuple[ft.TextField, ft.TextField]:
    texts = [c for c in _walk(app.root.content) if isinstance(c, ft.TextField)]
    date_field = next(c for c in texts if "التاريخ" in str(c.label))
    name_field = next(c for c in texts if "اسم" in str(c.label))
    return date_field, name_field


def _save(app) -> None:
    buttons = [
        c
        for c in _walk(app.root.content)
        if isinstance(c, ft.FilledButton) and "حفظ" in str(c.content)
    ]
    assert buttons, "لا زرّ حفظ"
    buttons[0].on_click(None)


def test_a_name_without_a_date_is_recorded_from_the_file_time(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        source = _photo(tmp_path / "incoming" / "IMG_0002.jpg")
        app.open_add_dialog(source) if hasattr(app, "open_add_dialog") else None
        date = datetime(2019, 7, 4, 12, 0, 0)
        app.show_add_form(source, date, "mtime")

        date_field, _name = _fields(app)
        # وقت الملف بديل لا وقت تصوير: لا يُملأ حقل الوقت بساعة لم تُقرأ.
        assert date_field.value == "2019-07-04", date_field.value

        _save(app)

        entry = next(iter(library.all_entries()))
        row = library.row(entry.rel_path)
        assert row["date_source"] == "mtime", row["date_source"]
        assert row["time_known"] == 0
    finally:
        library.close()


def test_a_name_with_a_date_is_recorded_from_the_name(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        source = _photo(tmp_path / "incoming" / "2026-05-01_101010.jpg")
        app.show_add_form(source, datetime(2026, 5, 1, 10, 10, 10), "name")

        date_field, _name = _fields(app)
        assert date_field.value == "2026-05-01 10:10:10"

        _save(app)

        entry = next(iter(library.all_entries()))
        row = library.row(entry.rel_path)
        assert row["date_source"] == "name"
        assert row["time_known"] == 1
    finally:
        library.close()


def test_an_edited_date_is_recorded_as_the_user_s(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        source = _photo(tmp_path / "incoming" / "IMG_0003.jpg")
        app.show_add_form(source, datetime(2019, 7, 4, 12, 0, 0), "mtime")

        date_field, _name = _fields(app)
        date_field.value = "2001-02-03 04:05:06"

        _save(app)

        entry = next(iter(library.all_entries()))
        row = library.row(entry.rel_path)
        assert row["date_source"] == "user", row["date_source"]
        assert row["date"] == "2001-02-03 04:05:06"
        assert row["time_known"] == 1
    finally:
        library.close()


def test_the_real_path_from_the_picker_records_the_file_time(tmp_path: Path) -> None:
    """المسار الحقيقي: `_add_paths` يحسب المصدر من الاسم أو من وقت الملف.

    هذا الاختبار يمرّ بالطريق الذي يسلكه المستخدم، ويسقط على الشيفرة القديمة
    عند الشرط نفسه: كانت تكتب «name» عن تاريخ جاء من وقت الملف.
    """
    app, library = build(tmp_path)
    try:
        source = _photo(tmp_path / "incoming" / "IMG_0007.jpg")

        app._add_paths([source])

        date_field, _name = _fields(app)
        assert date_field.value == datetime.fromtimestamp(
            source.stat().st_mtime
        ).strftime("%Y-%m-%d"), date_field.value

        _save(app)

        entry = next(iter(library.all_entries()))
        assert library.row(entry.rel_path)["date_source"] == "mtime"
    finally:
        library.close()


def test_the_real_path_records_the_name_when_it_carries_a_date(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        source = _photo(tmp_path / "incoming" / "2026-05-01_101010.jpg")

        app._add_paths([source])
        _save(app)

        entry = next(iter(library.all_entries()))
        row = library.row(entry.rel_path)
        assert row["date_source"] == "name"
        assert row["date"] == "2026-05-01 10:10:10"
    finally:
        library.close()
