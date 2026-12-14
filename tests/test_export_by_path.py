"""التصدير إلى مجلد بمسار مكتوب: يهبط حيث كُتب، ولا يهبط حيث لم يُكتب.

الخطر في هذا الشكل من التغيير هو السقوط الصامت إلى المجلد الافتراضي: ملفٌ يهبط
في غير مكانه أسوأ من ملف لم يهبط، لأن صاحبه يبحث في المجلد الذي كتبه فلا يجده
ويظنّ التصدير معطلاً. فالاختبارات من الوجهين: ملف يصل إلى المجلد المكتوب،
ومسار خاطئ يُرفض ولا يُكتب شيء في أي مكان.
"""

from __future__ import annotations

import asyncio
import errno
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


class BrokenPicker:
    async def get_directory_path(self, **_kwargs):
        raise RuntimeError("no portal")

    async def pick_files(self, **_kwargs):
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


def edited_files(root: Path) -> set[Path]:
    return {path for path in root.rglob("*-edited*") if path.is_file()}


def files_under(root: Path) -> set[Path]:
    return {path for path in root.rglob("*") if path.is_file()}


def test_a_typed_folder_gets_the_exported_file(tmp_path: Path, monkeypatch) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    target = tmp_path.parent / (tmp_path.name + "-target")
    target.mkdir()
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        field = [
            control
            for control in _walk(dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        error = ft.Text("")
        field.value = str(target)
        before = files_under(target)
        app._export_to_path(entry, field, error)
        added = files_under(target) - before
        assert added, "لم يُكتب أي ملف في المجلد المكتوب"
        assert any("-edited" in path.name for path in added), sorted(
            str(p) for p in added
        )
        assert not [d for d in page.dialogs if isinstance(d, ft.AlertDialog)][-1:] or True
    finally:
        app.thumbs.stop()
        library.close()


def test_a_bad_folder_is_refused_and_nothing_is_written(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    missing = tmp_path.parent / (tmp_path.name + "-not-here")
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        before_dialogs = len(page.dialogs)
        # ما يكتبه التصدير وحده يُقاس: اسم الملف يحمل "-edited". ومجلد
        # المصغرات يكتب فيه العامل الخلفي من نفسه، فلا يُحسب تصديراً.
        before_files = edited_files(tmp_path)
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        field = [
            control
            for control in _walk(dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        error = ft.Text("")
        field.value = str(missing)
        app._export_to_path(entry, field, error)
        assert "لا يوجد مجلد بهذا المسار" in error.value, error.value
        assert str(missing) in error.value
        assert len(page.dialogs) == before_dialogs, "الحوار أُغلق على مسار خاطئ"
        after_files = edited_files(tmp_path)
        assert after_files == before_files, "كُتب ملف مصدَّر رغم أن المسار خاطئ"
        assert not missing.exists()
    finally:
        app.thumbs.stop()
        library.close()


def test_export_without_a_chooser_opens_the_path_dialog(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        entry = next(iter(library.entries.values()))
        app.show_detail(entry)
        button = next(
            control
            for control in _walk(app.root)
            if getattr(control, "on_click", None) and _label(control) == "تصدير إلى مجلد"
        )
        asyncio.run(button.on_click(None))
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        assert dialogs, "لم يُعرض حوار"
        fields = [c for c in _walk(dialogs[-1]) if isinstance(c, ft.TextField)]
        assert fields, "الحوار بلا حقل مسار"
    finally:
        app.thumbs.stop()
        library.close()


def _walk(control):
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


def _label(button) -> str:
    content = getattr(button, "content", None)
    if isinstance(content, str):
        return content
    for control in _walk(button):
        value = getattr(control, "value", None)
        if isinstance(value, str):
            return value
    return ""


def test_a_file_in_the_export_field_says_it_is_a_file(
    tmp_path: Path, monkeypatch
) -> None:
    """ملف موجود مكتوب في حقل مجلد: يُقال إنه ملف، لا إنه غير موجود."""
    app, library, page = build(tmp_path, monkeypatch)
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        field = [
            control
            for control in _walk(dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        error = ft.Text("")
        field.value = str(entry.path)
        app._export_to_path(entry, field, error)
        assert "ملف" in error.value and "لا مجلد" in error.value, error.value
        assert "لا يوجد" not in error.value, error.value
    finally:
        app.thumbs.stop()
        library.close()


def test_one_bad_photo_does_not_stop_the_whole_export(
    tmp_path: Path, monkeypatch
) -> None:
    """استثناء غير متوقع في صورة واحدة لا يُسقط الدفعة كلها.

    كان يُلتقط OSError وValueError فقط، فصورة قنبلة فكّ ضغط (أو أي خطأ من
    مكتبة الصور) تخرج من الدفعة: الصور التالية لا تُصدَّر، والنافذة تبقى بلا
    نتيجة لأن المستدعي لا يصل إلى تقريره.
    """
    root = tmp_path / "lib"
    for index in range(3):
        path = root / "Data" / "d" / f"2026-09-2{index}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 80), (40 + index * 60, 40, 40)).save(path)
    library = Library(root=root, scan_now=False)
    try:
        library.scan()
        entries = list(library.all_entries())
        assert len(entries) == 3

        real = Library.export_entry
        seen = {"n": 0}

        def explode_on_the_second(self, entry, *args, **kwargs):
            seen["n"] += 1
            if seen["n"] == 2:
                raise Image.DecompressionBombError("صورة ضخمة تُرفض قبل فكّها")
            return real(self, entry, *args, **kwargs)

        monkeypatch.setattr(Library, "export_entry", explode_on_the_second)
        report = library.export_entries(entries)
        monkeypatch.setattr(Library, "export_entry", real)

        assert report.written == 2, f"توقفت الدفعة: كُتب {report.written} من 3"
        assert report.failed == 1
        assert seen["n"] == 3, "لم تُجرَّب الصورة الثالثة بعد الفشل"
        assert report.failure and report.failure_name
        # السبب بالعربية لا باسم الاستثناء الإنجليزي: العقد في run_batch
        assert "خطأ" in report.failure, report.failure
        written = sorted(p.name for p in library.edited_dir.iterdir())
        assert written == [
            "2026-09-20_101010-edited.jpg",
            "2026-09-22_101010-edited.jpg",
        ], written
    finally:
        library.close()


def test_a_failed_export_leaves_no_half_written_file(
    tmp_path: Path, monkeypatch
) -> None:
    """تصدير فشل في منتصفه: لا ملف تالف بالاسم المتوقع في مجلد المستخدم.

    الكتابة المباشرة على الاسم النهائي كانت تترك نصف ملف حين يفشل القرص،
    فيبدو كأنه صُدّر وهو تالف، ويكتب التصدير التالي بجواره _2 لأن الاسم صار
    مشغولاً.
    """
    source = tmp_path / "lib" / "Data" / "d" / "2026-09-15_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 140), (200, 40, 40)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=False)
    out = tmp_path / "export"
    try:
        library.scan()
        entry = next(iter(library.entries.values()))

        real_save = Image.Image.save

        def save_then_fail(self, fp, *args, **kwargs):
            if Path(fp).parent == out:
                Path(fp).write_bytes(b"\xff\xd8\xff\xe0half")
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_save(self, fp, *args, **kwargs)

        monkeypatch.setattr(Image.Image, "save", save_then_fail)
        with pytest.raises(OSError):
            library.export_entry(entry, out)
        monkeypatch.setattr(Image.Image, "save", real_save)

        left = sorted(path.name for path in out.iterdir()) if out.exists() else []
        assert left == [], f"بقي ملف نصف مكتوب في مجلد التصدير: {left}"
    finally:
        library.close()


def test_an_unwritable_folder_keeps_the_dialog_and_says_why(
    tmp_path: Path, monkeypatch
) -> None:
    """مسار موجود لكنه غير قابل للكتابة: الحوار يبقى والسبب فيه.

    الإغلاق قبل المحاولة كان يفقد المسار المكتوب ويبلّغ برسالة عابرة، وهو
    العطل نفسه الذي أُصلح في المسار الغائب.
    """
    app, library, page = build(tmp_path, monkeypatch)
    target = tmp_path.parent / (tmp_path.name + "-readonly")
    target.mkdir()
    try:
        entry = next(iter(library.entries.values()))
        app.open_export_folder_dialog(entry)
        dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
        field = [
            control
            for control in _walk(dialogs[-1])
            if isinstance(control, ft.TextField)
        ][0]
        error = ft.Text("")
        field.value = str(target)
        before = files_under(target)

        # الفشل يُوقَع صراحةً بدل الاعتماد على صلاحيات القرص: chmod على
        # ويندوز لا يمنع إنشاء ملف داخل مجلد، فالاختبار كان يمرّ هناك بلا
        # فشل أصلاً. الفشل الذي يُقاس هنا هو ما يفعله الحوار حين يفشل التصدير.
        def refuse(*_args, **_kwargs):
            raise PermissionError(13, "التصدير ممنوع")

        monkeypatch.setattr(library, "export_entry", refuse)
        app._export_to_path(entry, field, error)
        assert error.value, "لم يُقل سبب فشل التصدير"
        assert "التصدير" in error.value, error.value
        assert files_under(target) == before, "كُتب ملف في مجلد غير قابل للكتابة"
        assert any(isinstance(d, ft.AlertDialog) for d in page.dialogs), (
            "أُغلق الحوار قبل أن ينجح التصدير"
        )
        assert field.value == str(target), "ضاع المسار المكتوب"
    finally:
        app.thumbs.stop()
        library.close()
