"""مصدرا التصحيح الحقيقيان: بيانات الصورة نفسها، ووقت الملف.

عن دليل الحمرة: هذه الأزرار لم تكن موجودة قبل 1a6365b، فسقوط هذه الاختبارات
على الشيفرة القديمة هو «الزرّ غير معروض» لا «قيمة خاطئة». من يقرأ هذا بعد
ستة أشهر لا يظنّ أن شرطاً هنا أمسك رقماً مغلوطاً: ما يثبته كل اختبار هو
السلوك الجديد، لا تصحيح رقم قديم.

قبل هذا: التصحيح كان اسم الملف أو تاريخاً يكتبه بيده، ولا ثالث. فمن أخطأ في
تاريخ كتبه لم يجد في التطبيق طريقاً إلى التاريخ الحقيقي، وهو ما زال على
القرص: في بيانات الصورة، وفي وقت الملف. والضغط على المصدر يكتبه في الحقل
قبل الحفظ، فلا يُكتب تاريخ لم يره.

والساعة تتبع المصدر: وقت التصوير ساعة معروفة، ووقت النسخ ليس ساعة تصوير،
فيُملأ تاريخاً بلا ساعة ولا يُدّعى.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_date_correction import walk
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, *, taken: str | None) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "IMG_0001.jpg"
    image = Image.new("RGB", (400, 300), (40, 90, 140))
    if taken is None:
        image.save(path)
    else:
        exif = Image.Exif()
        exif[36867] = taken  # DateTimeOriginal
        image.save(path, exif=exif)
    library = Library(root=root)
    library.scan()
    return library


def open_dialog(library: Library):
    entry = library.all_entries()[0]
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    app._date_dialog(entry)
    dialog = app.page.dialogs[-1]
    field = next(
        control for control in walk(dialog) if isinstance(control, ft.TextField)
    )
    return app, entry, dialog, field


def button(dialog, label: str):
    for control in walk(dialog):
        if isinstance(control, ft.TextButton):
            content = getattr(control, "content", None)
            text = content if isinstance(content, str) else getattr(control, "text", "")
            if text == label:
                return control
    return None


def save(dialog) -> None:
    next(
        control for control in walk(dialog) if isinstance(control, ft.FilledButton)
    ).on_click(None)


def test_the_photo_can_date_itself_again(tmp_path: Path) -> None:
    """الضغط على «من بيانات الصورة» يكتب وقت التصوير في الحقل، والحفظ ينسبه إليها."""
    library = make_library(tmp_path, taken="2019:05:04 10:00:00")
    try:
        # صورة صحّحها بيده خطأً: تاريخها الآن تاريخه، والصورة ما زالت تقول غيره
        library.set_date(library.all_entries()[0], datetime(2001, 1, 1), True)
        app, entry, dialog, field = open_dialog(library)
        assert field.value == "2001-01-01 00:00", field.value
        target = button(dialog, "من بيانات الصورة")
        assert target is not None, "الزرّ غير معروض وصورة تحمل تاريخ تصوير"
        target.on_click(None)
        assert field.value == "2019-05-04 10:00", field.value

        save(dialog)
        row = library.row(entry.rel_path)
        assert row is not None
        assert row["date"] == "2019-05-04 10:00:00"
        assert row["date_source"] == "exif", "تاريخ من الصورة نُسب إلى غيره"
        assert row["time_known"] == 1, "وقت التصوير معروف، فلماذا أُخفي؟"
    finally:
        library.close()


def test_no_photo_button_when_the_photo_has_no_date(tmp_path: Path) -> None:
    """صورة بلا بيانات: لا زرّ يَعِد بتاريخ لا وجود له."""
    library = make_library(tmp_path, taken=None)
    try:
        _app, _entry, dialog, _field = open_dialog(library)
        assert button(dialog, "من بيانات الصورة") is None, (
            "زرّ «من بيانات الصورة» معروض لصورة لا بيانات لها"
        )
        assert button(dialog, "من وقت الملف") is not None, "لا طريق إلى وقت الملف"
    finally:
        library.close()


def test_the_file_time_is_offered_without_a_clock(tmp_path: Path) -> None:
    """وقت الملف يُملأ تاريخاً بلا ساعة: ساعة النسخ ليست ساعة التصوير."""
    library = make_library(tmp_path, taken=None)
    try:
        app, entry, dialog, field = open_dialog(library)
        target = button(dialog, "من وقت الملف")
        assert target is not None
        target.on_click(None)
        assert field.value == datetime.fromtimestamp(
            entry.path.stat().st_mtime
        ).strftime("%Y-%m-%d"), field.value

        save(dialog)
        row = library.row(entry.rel_path)
        assert row is not None
        assert row["date_source"] == "mtime", "وقت الملف نُسب إلى غيره"
        assert row["time_known"] == 0, "التطبيق ادّعى ساعة لم يعرفها"
    finally:
        library.close()


def test_editing_what_the_photo_filled_makes_it_his(tmp_path: Path) -> None:
    """ملأ من الصورة ثم غيّر بيده: التاريخ صار تاريخه، لا تاريخ الصورة."""
    library = make_library(tmp_path, taken="2019:05:04 10:00:00")
    try:
        app, entry, dialog, field = open_dialog(library)
        target = button(dialog, "من بيانات الصورة")
        assert target is not None
        target.on_click(None)
        field.value = "2019-05-06 08:30"

        save(dialog)
        row = library.row(entry.rel_path)
        assert row is not None
        assert row["date"] == "2019-05-06 08:30:00"
        assert row["date_source"] == "user", (
            "تاريخ غيّره بيده نُسب إلى بيانات الصورة"
        )
    finally:
        library.close()
