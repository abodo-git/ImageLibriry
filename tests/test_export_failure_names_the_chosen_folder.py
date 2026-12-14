"""فشل التصدير يسمّي المكان الذي فشل فيه، ويوجّه إلى الباب الذي يُصلحه.

التصدير إلى مجلد مكتوب يكتب في مجلد اختاره المستخدم، لا في مجلد المكتبة. وكان
`failure_text` يقول «لا صلاحية للكتابة في مجلد المكتبة. اختر مجلداً آخر من
الإعدادات»: مكانٌ خطأ، وبابٌ لا يوجد فيه هذا الإعداد أصلاً — فيُرسل صاحبه إلى
صلاحيات مجلد سليم، ولا يجد في الإعدادات ما يصلح الخطأ.

والثاني في المسار نفسه: `_export_target` كان يُنشئ المجلد المختار إن غاب
(`mkdir(parents=True, exist_ok=True)`)، فيُعيد إنشاء مجلد حُذف بين كتابة مساره
والكتابة فيه ويقول «تم التصدير» عن مجلد لا يعرف صاحبه أنه عاد. ومجلد البرنامج
يُنشأ كما كان: ذاك ملكه.
"""

from __future__ import annotations

import errno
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
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), (40, 90, 160)).save(folder / "p.jpg", quality=92)
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    target = tmp_path.parent / (tmp_path.name + "-out")
    target.mkdir()
    return app, library, page, target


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


def test_a_write_failure_in_the_chosen_folder_names_that_folder(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        field = [
            control
            for control in _walk(page.dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        field.value = str(target)
        error = ft.Text("")

        def cannot_write(self, *args, **kwargs):
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(Image.Image, "save", cannot_write)

        app._export_to_path(entry, field, error)

        assert [d for d in page.dialogs if isinstance(d, ft.AlertDialog)], (
            "أُغلق الحوار على فشل، فضاع المسار الذي كتبه المستخدم"
        )
        said = error.value
        assert "المجلد الذي اخترته" in said, said
        assert "من نافذة التصدير" in said, said
        assert "من الإعدادات" not in said, f"يوجّه إلى إعداد لا يوجد فيه: {said}"
        assert not [p for p in target.iterdir() if p.is_file()], "بقي نصف ملف"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_deleted_chosen_folder_is_not_recreated(tmp_path: Path) -> None:
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        target.rmdir()
        with pytest.raises(FileNotFoundError):
            library.export_entry(entry, target)
        assert not target.exists(), "أُنشئ مجلد حُذف، وقيل «تم التصدير»"
    finally:
        app.thumbs.stop()
        library.close()


def test_the_library_export_folder_is_still_created(tmp_path: Path) -> None:
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        if library.edited_dir.exists():
            for leftover in library.edited_dir.glob("*"):
                leftover.unlink()
            library.edited_dir.rmdir()
        assert not library.edited_dir.exists()

        written = library.export_entry(entry)

        assert written.exists(), "مجلد البرنامج لم يُنشأ"
        assert written.parent == library.edited_dir
    finally:
        app.thumbs.stop()
        library.close()


def test_a_vanished_folder_gets_a_way_out_that_works(tmp_path: Path) -> None:
    """«أعد التحديث» لا يُصلح مجلداً اختفى: المخرج يقول اختر مجلداً آخر."""
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        target.rmdir()
        error = ft.Text("")

        # الحوار نفسه يرفض مساراً غير موجود عند الضغط، فالحالة المقيسة هنا هي
        # السباق: المجلد كان موجوداً ثم اختفى بين الفحص والكتابة.
        app._export(entry, target, in_place=error)

        said = error.value
        assert "اختر مجلداً آخر من نافذة التصدير" in said, said
        assert "أعد التحديث" not in said, f"مخرج لا ينفع في هذه الحالة: {said}"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_vanished_photo_keeps_the_refresh_way_out(tmp_path: Path) -> None:
    """ضدّ المبالغة: ما اختفى هنا هو الصورة، فالمخرج هو إعادة القراءة."""
    app, library, page, target = build(tmp_path)
    try:
        entry = next(iter(library.entries.values()))
        entry.path.unlink()
        error = ft.Text("")
        field = ft.TextField(value=str(target))

        app._export_to_path(entry, field, error)

        said = error.value
        assert "اختفى الملف أو المجلد" in said, said
        assert "أعد التحديث" in said, said
        assert "اختر مجلداً آخر" not in said, f"مخرج لحالة أخرى: {said}"
    finally:
        app.thumbs.stop()
        library.close()
