"""قاعدة: في أصغر نافذة مدعومة (920x640) تبقى لمعاينة التفاصيل مساحة تُرى.

لماذا هذه القاعدة: بطاقة المعلومات تأخذ ارتفاعها كاملاً، والمعاينة تأخذ ما
تبقّى من العمود. عند 640 كان الباقي شريطاً بارتفاع 98 بكسل، فتُرسم الصورة
بنحو 150x100 - أصغر من مربّعها في الشبكة. الصورة تُفتح لتُرى، والانكماش كان
صامتاً: الشاشة لا تُمرَّر، فلا شيء يقول إن المعاينة طُلبت 240 وحصلت على 98.

الآن للمعاينة أرضية، وحين لا يكفي الارتفاع تُمرَّر الشاشة فتنزل البطاقة.
وعند الارتفاع الكبير يبقى السلوك كما كان: المعاينة تتمدد والبطاقة أسفلها.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def library_with(count: int, tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (1600, 1000), (40 + index * 30, 90, 140)).save(
            folder / f"2026-09-0{index + 1}_101010.jpg"
        )
    return Library(root=tmp_path)


def open_detail_at(library: Library, width: int, height: int):
    page = FakePage()
    page.width = width
    page.height = height
    page.window.width = width
    page.window.height = height
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.show_detail(library.all_entries()[0])
    body = instance.root.content.content
    viewport = body.controls[1]
    return instance, body, viewport


def finish(instance, library: Library) -> None:
    instance.thumbs.stop()
    library.close()


def test_the_preview_keeps_a_floor_at_the_minimum_window(tmp_path: Path) -> None:
    library = library_with(2, tmp_path)
    instance, body, viewport = open_detail_at(library, 920, 640)
    try:
        assert viewport.height == 240
        # طفل متمدد داخل عمود يُمرَّر ينكمش إلى صفر: الأرضية لا تُغني عن إلغائه
        assert not viewport.expand
        assert body.scroll == ft.ScrollMode.AUTO
    finally:
        finish(instance, library)


def test_a_tall_window_still_fills_with_the_photo(tmp_path: Path) -> None:
    library = library_with(2, tmp_path)
    instance, body, viewport = open_detail_at(library, 1200, 850)
    try:
        assert viewport.expand
        assert viewport.height is None
        assert not body.scroll
    finally:
        finish(instance, library)


def test_the_photo_sits_in_the_middle_after_the_window_resizes(
    tmp_path: Path, monkeypatch
) -> None:
    """الصورة عند 1x تُوسّط في نافذتها، لا تبقى حيث حُسبت لعرض النافذة الأول.

    ما حدث فعلاً: التخمين الأول جرى والنافذة 1280، فحُسب موضع الوسط لعرض 1180
    (470). جاء القياس الحقيقي فعرض 860، ولم يُعَد الوسط - قُيّد الموضع فقط -
    فبقيت الصورة ملتصقة بالحافة اليمنى: 470 فراغاً من اليمين و32 من اليسار.
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(2, tmp_path)
    instance, _body, _viewport = open_detail_at(library, 1280, 800)
    try:
        # العرض الأول كما وصل من العميل، ثم نافذة صغيرة كما في أصغر حجم
        instance._detail_area_changed(SimpleNamespace(width=1236, height=240))
        instance._detail_area_changed(SimpleNamespace(width=876, height=240))
        view_width, _ = instance._viewport
        width, _ = instance._image_screen_size()
        left_gap = instance._offset[0]
        right_gap = view_width - (left_gap + width)
        assert abs(left_gap - right_gap) <= 1
    finally:
        finish(instance, library)


def test_a_zoomed_photo_still_covers_its_window_after_a_resize(
    tmp_path: Path, monkeypatch
) -> None:
    """من كبّر ثم غيّر حجم النافذة لا يرى فراغاً: الصورة تبقى مغطية للنافذة."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _body, _viewport = open_detail_at(library, 1280, 800)
    try:
        instance._detail_area_changed(SimpleNamespace(width=1236, height=240))
        for _ in range(5):
            instance._detail_zoom_in()
        instance._detail_area_changed(SimpleNamespace(width=876, height=240))
        view_width, view_height = instance._viewport
        width, height = instance._image_screen_size()
        assert width >= view_width and height >= view_height
        assert instance._offset[0] <= 0 and instance._offset[0] + width >= view_width
        assert instance._offset[1] <= 0 and instance._offset[1] + height >= view_height
    finally:
        finish(instance, library)


def test_a_guessed_date_says_so_in_the_detail_view(tmp_path: Path) -> None:
    """التاريخ المخمَّن يُقال في بطاقة التفاصيل، والمأخوذ من الاسم لا يُقال."""
    library = library_with(1, tmp_path)
    try:
        entry = library.all_entries()[0]
        assert entry.date_source == "name"
        instance, _body, _viewport = open_detail_at(library, 920, 640)

        def texts(control) -> list[ft.Text]:
            found: list[ft.Text] = []
            stack = [control]
            while stack:
                node = stack.pop()
                if isinstance(node, ft.Text):
                    found.append(node)
                for attr in ("content", "controls"):
                    child = getattr(node, attr, None)
                    if isinstance(child, list):
                        stack.extend(child)
                    elif child is not None:
                        stack.append(child)
            return found

        note = "هذا التاريخ من وقت تعديل الملف، لا من الصورة"
        shown = [text for text in texts(instance.root) if text.value == note]
        assert shown, "السطر غير موجود في بطاقة التفاصيل"
        assert all(text.visible is False for text in shown), (
            "السطر ظاهر لصورة تاريخها من اسمها"
        )

        # والآن صورة تاريخها من تاريخ تعديل الملف
        entry.date_source = "mtime"
        instance.show_detail(entry)
        shown = [text for text in texts(instance.root) if text.value == note]
        assert shown and any(text.visible is not False for text in shown), (
            "السطر لا يظهر حين يكون التاريخ مخمَّناً"
        )
    finally:
        library.close()
