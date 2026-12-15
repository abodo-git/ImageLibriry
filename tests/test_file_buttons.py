"""قاعدة: الزرّان اللذان يحرّكان ملفات المستخدم يُقاسان عند الزرّ نفسه.

جرد الأزرار وجد اثنين يمسّان ملفات صاحب المكتبة بلا اختبار يضغط الزرّ:
«إضافة الصور» من الاختيار المتعدد (`_start_bulk_add`)، و«إفراغ السلة»
(`confirm_empty`) — والثاني هو الفعل الوحيد الذي لا رجعة فيه في البرنامج.

المسارات التي تحتهما مقيسة في النواة (`import_files`، `empty_trash`). الذي لم
يُقس هو الوصلة والرسالة: زرّ يقول «حُذف نهائياً» والملفات على القرص هو أسوأ من
زرّ لا يقول شيئاً.
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def build(tmp_path: Path, photos: int = 2):
    root = tmp_path / "lib"
    for index in range(photos):
        make_image(root / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg",
                   (index * 70, 20, 30))
    root.mkdir(parents=True, exist_ok=True)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return app, page, library


def files_in_data(root: Path) -> list[Path]:
    return sorted(path for path in (root / "Data").rglob("*") if path.is_file())


def last_snack(page) -> ft.SnackBar:
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar), snack
    return snack


def filled_button(dialog: ft.AlertDialog) -> ft.FilledButton:
    for action in dialog.actions:
        if isinstance(action, ft.FilledButton):
            return action
    raise AssertionError("الحوار بلا زرّ رئيسي")


def test_the_bulk_add_door_copies_every_chosen_file(tmp_path: Path) -> None:
    app, page, library = build(tmp_path, photos=0)
    try:
        sources = [
            make_image(tmp_path / "outside" / f"p{index}.jpg", (index * 60, 20, 30))
            for index in (1, 2, 3)
        ]

        app._start_bulk_add(sources)  # صفحة بلا خيوط: يجري في المكان

        on_disk = files_in_data(tmp_path / "lib")
        assert len(on_disk) == 3, [path.name for path in on_disk]
        copied = [path.read_bytes() for path in on_disk]
        for source in sources:
            assert source.read_bytes() in copied, source.name
            assert source.exists(), f"{source.name} نُقل بدل أن يُنسخ"
        assert "أُضيفت 3 صور" in last_snack(page).content.value
    finally:
        app.thumbs.stop()
        library.close()


def test_emptying_the_trash_from_the_dialog_deletes_the_files(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        for entry in library.all_entries():
            library.trash(entry)
        # في السلة لا في المكتبة: الملف انتقل، ولم يُحذف بعد.
        paths = [entry.path for entry in library.trashed_entries()]
        assert len(paths) == 2 and all(path.exists() for path in paths)

        app._trash_dialog()
        filled_button(page.dialogs[-1]).on_click(None)  # «إفراغ السلة» يسأل مرة ثانية
        confirm = page.dialogs[-1]
        assert "ولا يمكن التراجع" in confirm.content.value
        filled_button(confirm).on_click(None)  # «حذف نهائياً»

        assert not any(path.exists() for path in paths), (
            "قيل «حُذف نهائياً» والملفات ما زالت على القرص"
        )
        assert library.trashed_entries() == []
        said = last_snack(page).content.value
        assert "حُذف" in said and "نهائياً" in said, said
    finally:
        app.thumbs.stop()
        library.close()


def test_an_empty_that_fails_does_not_say_deleted(tmp_path: Path, monkeypatch) -> None:
    """الفعل الذي لا رجعة فيه: ما لم يُحذف لا يُعلن محذوفاً."""
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        victim = entries[1]
        for entry in entries:
            library.trash(entry)
        real_purge = library.purge

        def flaky(entry):
            if entry.rel_path == victim.rel_path:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_purge(entry)

        monkeypatch.setattr(library, "purge", flaky)

        app._trash_dialog()
        filled_button(page.dialogs[-1]).on_click(None)
        filled_button(page.dialogs[-1]).on_click(None)

        assert victim.path.exists(), "قيل إنه تعذّر حذفه وهو محذوف"
        said = last_snack(page).content.value
        assert "تعذّر" in said, said
        assert victim.name in said, f"لم يُسمَّ الفاشل: {said}"
        assert "القرص ممتلئ" in said, said
        # الحذف الجزئي يُقال بعدده: ما ذهب يُقال ذهب، وما تعذّر يُقال تعذّر.
        # والممنوع هو سطر النجاح وحده، لأنه يقول إن السلة فرغت ولم تفرغ.
        assert "حُذفت نهائياً: صورتان" not in said, f"أُعلن نجاح كامل في رسالة فشل: {said}"
        assert "والباقي في السلة: صورة واحدة" in said, said
    finally:
        app.thumbs.stop()
        library.close()
