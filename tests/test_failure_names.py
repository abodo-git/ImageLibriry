"""فشل جماعي: الرسالة تقول أي صورة تعطّلت ولماذا، لا عدداً مجهولاً.

«تعذّر صورتان: القرص ممتلئ» صحيحة لكنها لا تدلّ على الصورة التي أوقفت
العمل، فلا يعرف المستخدم ماذا ينقل أو ماذا يفرّغ. الاسم يأتي من التقرير
معزولاً حتى لا يزحزح كلمات الجملة العربية.
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
import pytest
from test_ui_flows import FakePage, make_image

import core
import main as app_module
from core import Library, TrashReport
from ui.library import _failed_name


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """عناصر ``FakePage`` ليست على صفحة، فتحديثها يرفع — ولا معنى له هنا.

    كان هذا الملف ينجح داخل الحزمة ويسقط وحده (3 سقطت / 1 نجح، 06:25) لأن
    ``test_crop_frame`` كان يضبط ``ft.BaseControl.update`` ضبطاً لا يُعاد،
    فيصل إلينا ونحن لا نطلب شيئاً. الحارس الآن يمنع ذلك، والحارس هنا مكتوب.
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def test_trash_report_names_the_first_photo_that_failed(tmp_path: Path, monkeypatch) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-05-02_101010.jpg", color=(9, 9, 90))
    library = Library(root=tmp_path)
    entries = library.all_entries()
    target = entries[1]

    real_trash = library.trash

    def flaky(entry):
        if entry.rel_path == target.rel_path:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_trash(entry)

    monkeypatch.setattr(library, "trash", flaky)
    report = library.trash_entries(entries)

    assert report.trashed == 1
    assert report.failed == 1
    assert report.failure == "القرص ممتلئ، فلا مساحة لنسخ الصور"
    assert report.failure_name == target.name
    assert target.name in _failed_name(report)
    library.close()


def test_batch_export_message_names_the_photo_and_the_reason(tmp_path: Path, monkeypatch) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entries = library.all_entries()
    instance.selected = {entry.rel_path: entry for entry in entries}
    report = core.ExportReport(
        written=0,
        failed=1,
        failure="القرص ممتلئ، فلا مساحة لنسخ الصور",
        failure_name=entries[0].name,
        planned=1,
    )
    monkeypatch.setattr(library, "export_entries", lambda *a, **k: report)

    instance._batch_export(None)

    texts = [item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)]
    assert any(entries[0].name in text and "القرص ممتلئ" in text for text in texts)
    instance.thumbs.stop()
    library.close()


def test_a_batch_export_that_drops_exif_is_not_a_plain_success(
    tmp_path: Path, monkeypatch
) -> None:
    """«صُدّرت 3» وحدها تجعل المستخدم يبني على ملفات ناقصة البيانات."""
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entries = library.all_entries()
    instance.selected = {entry.rel_path: entry for entry in entries}
    report = core.ExportReport(
        written=1,
        planned=1,
        exif_lost=1,
        exif_note="بيانات EXIF في الصورة غير مقروءة، فصُدّرت بلا بياناتها",
    )
    monkeypatch.setattr(library, "export_entries", lambda *a, **k: report)

    instance._batch_export(None)

    texts = [item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)]
    assert texts, "لا رسالة بعد التصدير"
    said = texts[-1]
    assert "بيانات EXIF" in said
    assert "لم تُنقل" in said
    assert "الأصل لم يُمسّ" in said
    instance.thumbs.stop()
    library.close()


def test_a_batch_delete_that_moved_nothing_names_the_photo(tmp_path: Path, monkeypatch) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entries = library.all_entries()
    instance.selected = {entry.rel_path: entry for entry in entries}
    report = TrashReport(
        trashed=0,
        failed=1,
        failure="لا صلاحية للكتابة في مجلد المكتبة",
        failure_name=entries[0].name,
        planned=1,
    )
    monkeypatch.setattr(library, "trash_entries", lambda *a, **k: report)

    instance._batch_delete(None)
    dialogs = [item for item in page.dialogs if isinstance(item, ft.AlertDialog)]
    dialog = dialogs[-1]
    for action in dialog.actions:
        if getattr(action, "content", "") == "حذف":
            action.on_click(None)

    texts = [item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)]
    assert any(entries[0].name in text and "صلاحية" in text for text in texts)
    instance.thumbs.stop()
    library.close()
