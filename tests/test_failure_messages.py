"""رسالة الفشل تقول ما جرى، ولماذا بلغة المستخدم، وعلى أي صورة، وما العمل.

كانت رسائل الفشل تضع نص النظام كما هو داخل جملة عربية:
"تعذر إنشاء المصغرة: [Errno 28] No space left on device" — بلا اسم الصورة
وبلا مخرج. هذه الاختبارات تفحص الرسالة نفسها، وتمنع أي استثناء خام من العودة
إلى أي رسالة يراها المستخدم.
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
from test_ui_flows import FakePage, make_image

import main as app_module
from core import Library
from ui import base as base_module
from ui import detail as detail_module
from ui import settings as settings_module


def app_sources() -> list[Path]:
    ui_dir = Path(base_module.__file__).parent
    return [Path(app_module.__file__), *sorted(ui_dir.glob("*.py"))]


def test_no_raw_exception_reaches_a_message_the_user_reads() -> None:
    offenders: list[str] = []
    for path in app_sources():
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if "{exc}" in line or "{error}" in line:
                if path.name == "base.py" and "``{exc}``" in line:
                    continue
                offenders.append(f"{path.name}:{number}")
    assert offenders == [], (
        "رسالة فشل تعرض نص الاستثناء الخام في: " + "، ".join(offenders)
    )


def test_the_disk_full_reason_comes_with_a_way_out() -> None:
    text = base_module.failure_text(
        "إنشاء المصغرة", OSError(errno.ENOSPC, "No space left on device")
    )
    assert "القرص ممتلئ" in text
    assert "فرّغ مساحة" in text
    assert "No space left" not in text


def test_a_permission_error_says_where_to_go() -> None:
    text = base_module.failure_text("التصدير", OSError(errno.EACCES, "denied"))
    assert "صلاحية" in text
    assert "مجلداً آخر" in text


def test_a_vanished_folder_says_how_to_continue() -> None:
    text = base_module.failure_text("الاستيراد", OSError(errno.ENOENT, "gone"))
    assert "اختفى" in text
    assert "أعد التحديث" in text


def test_the_failure_names_the_photo(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    entry = library.entries["d/2026-05-01_101010.jpg"]
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance._box = (0.0, 0.0, 0.5, 0.5)
    instance._crop_source = (200, 200)
    instance._crop_dims = (200, 200)

    def full_disk(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    library.make_thumbnail = full_disk  # type: ignore[method-assign]
    try:
        assert instance._save_crop(entry) is False
        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert texts, "لم تُعرض أي رسالة عن الفشل"
        shown = texts[-1]
        assert "إنشاء المصغرة" in shown
        # اسم الملف لا الاسم المعروض: الرسالة والسجل يقولا الشيء نفسه
        assert Path(entry.rel_path).name in shown
        assert "القرص ممتلئ" in shown
        assert "فرّغ مساحة" in shown
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_import_failure_uses_the_same_words(tmp_path: Path) -> None:
    """القاعدة تنسحب على الشاشات: نفس السبب يُقال بنفس الكلمات في كل مكان."""
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    def full_disk(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    library.import_folder = full_disk  # type: ignore[method-assign]
    try:
        source = tmp_path / "source"
        source.mkdir()
        instance._start_import(source)
        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert any("القرص ممتلئ" in text for text in texts)
        assert not any("No space left" in text for text in texts)
    finally:
        instance.thumbs.stop()
        library.close()


def test_settings_and_detail_share_the_wording() -> None:
    """الشاشتان تستخدمان المصنع نفسه، لا صياغة خاصة لكل واحدة."""
    for module in (detail_module, settings_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "failure_text(" in source

def _image_sources(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Image):
            found.append(node.src)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def _all_text(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        value = getattr(node, "value", None)
        if isinstance(value, str):
            found.append(value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_a_preview_that_cannot_be_built_is_explained_on_the_screen(
    tmp_path: Path, monkeypatch
) -> None:
    """السقوط إلى الأصل كان صامتاً: صورة مائلة تبقى مائلة بلا سبب ظاهر."""
    path = make_image(tmp_path / "Data" / "d" / "2026-11-04_090000.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    def full_disk(entry, max_side=0):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(library, "preview_path", full_disk)
    try:
        entry = library.all_entries()[0]
        instance.show_detail(entry)

        said = " ".join(_all_text(instance.root.content))
        assert "تجهيز المعاينة" in said
        assert "القرص ممتلئ" in said
        assert "بلا دوران أو تسوية" in said
        assert "التصدير يطبّق التعديلات" in said
        # المعروضة هي الأصل، لأن المعاينة تعذّرت
        assert str(path) in _image_sources(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_an_export_that_drops_exif_is_not_called_a_success(
    tmp_path: Path, monkeypatch
) -> None:
    """"تم التصدير" وحدها تجعل المستخدم يظن أن كل شيء انتقل."""
    make_image(tmp_path / "Data" / "d" / "2026-11-04_090000.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        monkeypatch.setattr(
            Library,
            "_export_exif",
            staticmethod(lambda image: (None, "بيانات EXIF في الصورة غير مقروءة")),
        )

        instance._export(entry, None)

        snack = page.dialogs[-1]
        assert isinstance(snack, ft.SnackBar)
        said = snack.content.value
        assert "بيانات EXIF" in said
        assert "الأصل لم يُمسّ" in said
    finally:
        instance.thumbs.stop()
        library.close()


def test_an_unrecognised_error_is_never_english() -> None:
    """نصّ النظام الإنجليزي لا يصل إلى الشاشة ولو لم يعرف البرنامج نوعه."""
    from core import describe_io_error, failure_record

    said = describe_io_error(ValueError("boom"))
    assert not any("a" <= char.lower() <= "z" for char in said), said
    assert "غير متوقع" in said
    # والتفصيل في السجل بنوعه ونصّه، وإلا صار النوع الجديد لا يُعرف أبداً
    assert failure_record(ValueError("boom")) == "ValueError: boom"


def test_a_message_written_for_the_owner_passes_through() -> None:
    """رسالة عربية مكتوبة في هذا المستودع أنفع من جملة عامة تُخفيها."""
    from core import UserFacingValueError, describe_io_error

    assert describe_io_error(UserFacingValueError("اسم غير صالح")) == "اسم غير صالح"


def test_a_system_message_containing_arabic_does_not_slip_through() -> None:
    """الحكم بالنوع لا بالحروف: نصّ نظام فيه مسار عربي يبقى غير مقروء."""
    from core import describe_io_error

    said = describe_io_error(OSError(0, "cannot open '/صور/سفر/صورة.jpg'"))
    assert "cannot open" not in said
    assert "غير متوقع" in said


def test_every_user_facing_raise_is_arabic() -> None:
    """النوع يعني «هذا يصل إلى الشاشة كما هو»، فإنجليزي تحته لا يُقرأ.

    الحكم بالنوع جعل العلامة باباً جديداً: رسالة إنجليزية تحته تمرّ إلى
    الشاشة كما تمرّ العربية - وهو العطل الذي جاء هذا العمل كلّه من أجله.
    """
    import re

    offenders: list[str] = []
    for path in [Path(__file__).resolve().parent.parent / "core.py", *app_sources()]:
        if path.suffix != ".py":
            continue
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"raise UserFacing\w*\(", text):
            window = text[match.start():match.start() + 400]
            if not any("\u0600" <= char <= "\u06ff" for char in window):
                line = text[:match.start()].count("\n") + 1
                offenders.append(f"{path.name}:{line}")
    assert not offenders, "رسالة تحت نوع يمرّ إلى الشاشة بلا حرف عربي: " + ", ".join(offenders)
