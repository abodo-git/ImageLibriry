"""اختبار دخاني للواجهة: بناء كل الشاشات دون تشغيل تطبيق Flet فعلي."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image
from test_crop_frame import drag

from core import Library
from main import ImageLibraryApp


class FakeWindow:
    width = 0
    height = 0
    min_width = 0
    min_height = 0


class FakeServices:
    def __init__(self) -> None:
        self.registered = []

    def register_service(self, service) -> None:
        self.registered.append(service)


class FakePage:
    """أقل صفحة ممكنة تكفي لبناء عناصر التحكم."""

    def __init__(self) -> None:
        self.title = ""
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = FakeWindow()
        self.services = FakeServices()
        self.dialogs = []
        self.added = None

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None


def make_image(path: Path, color=(40, 90, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 400), color).save(path)
    return path


def test_all_screens_build(tmp_path: Path, monkeypatch) -> None:
    # لا توجد صفحة حقيقية في الاختبار، لذا نعطّل إرسال التحديثات
    import flet as ft

    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)

    image = make_image(
        tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg"
    )
    make_image(
        tmp_path / "Data" / "08-Dec-2026" / "2026-12-08_022624.jpg",
        color=(10, 20, 30),
    )
    library = Library(root=tmp_path)
    page = FakePage()

    app = ImageLibraryApp(page, library=library)
    assert page.rtl is True
    assert page.title == "مكتبة الصور"

    entry = library.all_entries()[0]
    other = library.all_entries()[1]
    library.link_duplicates([entry.rel_path, other.rel_path])
    app.show_detail(entry)
    app._rename_dialog(entry)
    app._delete_dialog(entry)

    app.show_crop(entry, return_to_detail=True)
    # حساب التحديد يعتمد على أبعاد العرض
    drag(app, (10, 20), (100, 120))
    assert app.selection_label.value.startswith("المحدد:")
    app._select_square(None)
    app._select_all(None)

    app.show_add_form(image, datetime(2026, 12, 7, 2, 26, 24), "name")
    app._move_dialog(entry)
    app._open_link_dialog(entry)
    app._on_create_category(None)
    app._select_category("07-Dec-2026")
    app.show_library()

    # الرسائل العابرة (SnackBar) ليست حوارات: عدّها كان يُسقط الاختبار عند
    # أول رسالة، لا عند حوار ناقص.
    dialogs = [item for item in page.dialogs if not isinstance(item, ft.SnackBar)]
    assert len(dialogs) == 5  # تسمية، حذف، نقل، ربط، تصنيف جديد

