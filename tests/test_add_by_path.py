"""إضافة صور بمساراتها: الحقل يقبل، والمسار الخاطئ يُرفض في مكانه.

نافذة الاختيار ليست في كل بيئة، والرسالة وحدها تترك المستخدم أمام عمل يدوي.
هذه الاختبارات تقيس الطريق البديل نفسه: صورة تُضاف، ومسار غائب لا يُغلق الحوار.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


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
    app.show_library()
    return app, library, page


def dialog_parts(app):
    """حقل المسار وسطر الخطأ من الحوار المفتوح."""
    dialogs = [d for d in app.page.dialogs if isinstance(d, ft.AlertDialog)]
    assert dialogs, "لم يُعرض حوار"
    stack = [dialogs[-1]]
    field = None
    error = None
    while stack:
        item = stack.pop()
        if isinstance(item, ft.TextField):
            field = item
        if isinstance(item, ft.Text) and item.value == "":
            error = item
        for attr in ("controls", "content", "actions"):
            child = getattr(item, attr, None)
            if isinstance(child, list):
                stack.extend(c for c in child if isinstance(c, ft.Control))
            elif isinstance(child, ft.Control):
                stack.append(child)
    assert field is not None, "الحوار بلا حقل مسار"
    return field, error


def test_a_typed_path_opens_the_add_form_for_that_photo(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    outside = tmp_path.parent / (tmp_path.name + "-incoming")
    photo = make_image(outside / "2026-12-09_101010.jpg", (90, 40, 160))
    try:
        app.open_add_by_path_dialog()
        field, error = dialog_parts(app)
        field.value = str(photo)
        app._add_by_path(field, error)
        # نموذج الإضافة شاشة لا حوار: الدليل أنه أخذ هذه الصورة بعينها.
        assert app.pending_source == photo, app.pending_source
    finally:
        app.thumbs.stop()
        library.close()


def test_a_path_that_does_not_exist_is_refused_without_closing(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        app.open_add_by_path_dialog()
        before = len(page.dialogs)
        field, error = dialog_parts(app)
        field.value = str(tmp_path / "لا-يوجد.jpg")
        app._add_by_path(field, error)
        assert error is not None
        assert "لا يوجد ملف بهذا المسار" in error.value, error.value
        assert len(page.dialogs) == before, "الحوار أُغلق على مسار غير موجود"
        assert not library.entries or "لا-يوجد.jpg" not in str(library.entries)
    finally:
        app.thumbs.stop()
        library.close()


def test_several_paths_are_added_together(tmp_path: Path, monkeypatch) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    outside = tmp_path.parent / (tmp_path.name + "-batch")
    first = make_image(outside / "2026-12-10_101010.jpg", (10, 200, 60))
    second = make_image(outside / "2026-12-11_101010.jpg", (200, 60, 10))
    try:
        app.open_add_by_path_dialog()
        field, error = dialog_parts(app)
        field.value = f"{first}\n{second}"
        app._add_by_path(field, error)
        # الاستيراد ينسخ الصور إلى Data، فالمقارنة بالأسماء لا بمساراتها الأصلية.
        added = {entry.path.name for entry in library.entries.values()}
        assert first.name in added, sorted(added)
        assert second.name in added, sorted(added)
    finally:
        app.thumbs.stop()
        library.close()


def test_the_example_is_one_unbreakable_run_of_the_right_platform() -> None:
    """المثال مسار واحد بلا فراغ، ولا يُلفّ، ويتبع نظام التشغيل."""
    from ui.library import path_example

    posix = path_example("posix")
    windows = path_example("nt")
    assert posix.startswith("/"), posix
    assert windows.startswith("C:\\"), windows
    for example in (posix, windows):
        assert " " not in example and "\n" not in example, example


def test_the_example_is_outside_the_field_and_cannot_wrap(
    tmp_path: Path, monkeypatch
) -> None:
    """السطر تحت الحقل، وبلا التفاف: المثال لا يختفي عند أول حرف ولا ينكسر."""
    app, library, page = build(tmp_path, monkeypatch)
    try:
        app.open_add_by_path_dialog()
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        content = dialogs[-1].content
        fields = [c for c in content.controls if isinstance(c, ft.TextField)]
        assert fields, "الحوار بلا حقل"
        assert not (fields[0].hint_text or ""), "المثال ما زال داخل الحقل"
        examples = [
            c
            for c in content.controls
            if isinstance(c, ft.Text) and "Pictures" in (c.value or "")
        ]
        assert examples, "لا سطر مثال تحت الحقل"
        example = examples[0]
        assert example.no_wrap is True
        assert example.max_lines == 1
    finally:
        app.thumbs.stop()
        library.close()


def test_a_folder_in_the_add_field_says_it_is_a_folder(tmp_path: Path, monkeypatch) -> None:
    """مسار موجود لكنه مجلد: يُقال إنه مجلد، لا إنه غير موجود."""
    app, library, page = build(tmp_path, monkeypatch)
    folder = tmp_path.parent / (tmp_path.name + "-a-folder")
    folder.mkdir()
    try:
        app.open_add_by_path_dialog()
        field, error = dialog_parts(app)
        before = len(page.dialogs)
        field.value = str(folder)
        app._add_by_path(field, error)
        assert error is not None
        assert "مجلد" in error.value and str(folder) in error.value, error.value
        assert "لا يوجد ملف" not in error.value, error.value
        assert len(page.dialogs) == before, "الحوار أُغلق على مسار مجلد"
    finally:
        app.thumbs.stop()
        library.close()


def test_no_message_claims_a_desktop_version() -> None:
    """لا رسالة تقول «نسخة سطح المكتب»: هذا هو البرنامج، ولا نسخة أخرى."""
    from pathlib import Path

    from ui import base as base_module

    ui_dir = Path(base_module.__file__).parent
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(ui_dir.glob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "نسخة سطح المكتب" in line
    ]
    assert offenders == [], "رسائل تدّعي نسخة سطح المكتب: " + "، ".join(offenders)
