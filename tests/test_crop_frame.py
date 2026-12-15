"""قاعدة: إطار القص يُحدَّد ويُحرَّك ويُكبَّر، والمقابض لا تتغيّر مع التكبير.

ثلاثة أشياء تُقاس هنا لأنها تُرى بالعين ولا تُحسب: حجم المقبض بالبكسل عند 1x
وعند 4x، والطرف المقابل يبقى مثبتاً أثناء تغيير الحجم، والصورة لا تتحرك تحت
الإطار أثناء سحبه - كل سحب يفعل شيئاً واحداً يُقرَّر عند الضغط.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """لا صفحة حقيقية هنا، فتحديث عنصر تحكم لا معنى له — ويُعاد بعده.

    كان الضبط إسناداً مباشراً داخل كل اختبار بلا إعادة: يبقى في العملية
    كلها، فيصمت خطأ «Control must be added to the page first» في كل اختبار
    يعمل بعده. و``test_failure_names`` كان ينجح داخل الحزمة ويسقط وحده لأنه
    كان يعتمد على هذا التسريب.
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)

def drag(instance, start: tuple[float, float], end: tuple[float, float]) -> None:
    """سحب واحد كالذي يرسله العميل: ضغط، تحديث، ثم إفلات."""
    instance._crop_pan_start(
        SimpleNamespace(local_position=SimpleNamespace(x=start[0], y=start[1]))
    )
    instance._crop_pan_update(
        SimpleNamespace(local_position=SimpleNamespace(x=end[0], y=end[1]))
    )
    instance._crop_pan_end(None)


def open_crop(tmp_path: Path, size=(800, 600)):
    make = tmp_path / "Data" / "d" / "2026-09-01_101010.jpg"
    make.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (40, 90, 140)).save(make)
    library = Library(root=tmp_path)
    page = SimpleNamespace(
        width=1200,
        height=850,
        dialogs=[],
        added=None,
        update=lambda: None,
        run_thread=lambda handler, *args: handler(*args),
        show_dialog=lambda dialog: page.dialogs.append(dialog),
        pop_dialog=lambda: page.dialogs.pop() if page.dialogs else None,
        add=lambda control: None,
        window=SimpleNamespace(width=1200, height=850, min_width=920, min_height=640),
        services=SimpleNamespace(),
        title="",
        rtl=False,
        padding=None,
        bgcolor=None,
        theme_mode=None,
    )
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entry = library.all_entries()[0]
    instance.show_crop(entry, return_to_detail=False)
    return instance, library, entry


def test_the_handles_are_the_same_pixel_size_at_one_x_and_four_x(tmp_path: Path) -> None:
    """سبب التصميم نفسه: المقابض على الشاشة لا داخل شجرة مكبَّرة."""
    instance, library, _entry = open_crop(tmp_path)
    try:
        one_x = [(h.width, h.height) for h in instance.handles.values()]
        instance._zoom_to(4.0)
        four_x = [(h.width, h.height) for h in instance.handles.values()]
        assert one_x == four_x == [(instance.HANDLE, instance.HANDLE)] * 8
    finally:
        library.close()


def test_dragging_inside_the_frame_moves_it_and_leaves_the_image_alone(
    tmp_path: Path,
) -> None:
    instance, library, _entry = open_crop(tmp_path)
    try:
        instance._box = (0.25, 0.25, 0.75, 0.75)
        instance._draw(refresh=False)
        offset_before = tuple(instance._offset)
        centre = instance._screen_point(0.5, 0.5)
        drag(instance, centre, (centre[0] + 40, centre[1] + 30))
        assert tuple(instance._offset) == offset_before, "تحركت الصورة تحت الإطار"
        left, top, right, bottom = instance._box
        assert (left, top) != (0.25, 0.25)
        assert abs((right - left) - 0.5) < 1e-6
        assert abs((bottom - top) - 0.5) < 1e-6
    finally:
        library.close()


def test_resizing_keeps_the_opposite_edge_where_it_was(tmp_path: Path) -> None:
    instance, library, _entry = open_crop(tmp_path)
    try:
        instance._box = (0.2, 0.2, 0.8, 0.8)
        instance._draw(refresh=False)
        corner = instance._screen_point(0.8, 0.8)
        drag(instance, corner, (corner[0] - 60, corner[1] - 40))
        left, top, right, bottom = instance._box
        assert abs(left - 0.2) < 1e-6 and abs(top - 0.2) < 1e-6, "تحرّك الطرف المقابل"
        assert right < 0.8 and bottom < 0.8
    finally:
        library.close()


def test_the_frame_cannot_be_dragged_outside_the_image(tmp_path: Path) -> None:
    instance, library, _entry = open_crop(tmp_path)
    try:
        instance._box = (0.1, 0.1, 0.4, 0.4)
        instance._draw(refresh=False)
        centre = instance._screen_point(0.25, 0.25)
        drag(instance, centre, (centre[0] - 5000, centre[1] - 5000))
        left, top, right, bottom = instance._box
        assert (left, top) == (0.0, 0.0)
        assert right <= 1.0 and bottom <= 1.0
    finally:
        library.close()


def test_zoom_keeps_the_frame_centre_where_it_was(tmp_path: Path) -> None:
    """التكبير حول الإطار لا حول النافذة."""
    instance, library, _entry = open_crop(tmp_path)
    try:
        # إطار خارج المركز: إطار في المنتصف لا يفرّق بين التكبير حوله وحول
        # مركز النافذة، فيمرّ الاختبار حتى لو كبّرنا حول النافذة.
        instance._box = (0.1, 0.1, 0.35, 0.45)
        instance._draw(refresh=False)
        anchor = ((0.1 + 0.35) / 2, (0.1 + 0.45) / 2)
        before = instance._screen_point(*anchor)
        instance._zoom_in()
        after = instance._screen_point(*anchor)
        assert abs(before[0] - after[0]) < 1e-6 and abs(before[1] - after[1]) < 1e-6
        assert instance._zoom == 1.25
    finally:
        library.close()


def test_the_saved_crop_is_the_normalised_box(tmp_path: Path) -> None:
    """ما يُحفظ إحداثيات صورة (0..1): التكبير عرض لا يغيّر ما سيُقص."""
    instance, library, entry = open_crop(tmp_path)
    try:
        saved: list[tuple[float, float, float, float]] = []
        library.make_thumbnail = lambda e, box: saved.append(box) or None  # type: ignore[method-assign]
        instance._box = (0.25, 0.5, 0.75, 0.75)
        instance._zoom_to(3.0)
        assert instance._save_crop(entry) is True
        assert saved == [(0.25, 0.5, 0.75, 0.75)]
    finally:
        library.close()


def test_the_gesture_is_chosen_once_at_pointer_down(tmp_path: Path) -> None:
    """القاعدة تغيّرت بقرار: فوق 1x السحب يحرّك الصورة لا الإطار.

    وما زال القرار يُتخذ عند الضغط لا في أثناء السحب: تغيير التكبير في منتصف
    السحب لا يبدّل ما يفعله السحب الجاري.
    """
    instance, library, _entry = open_crop(tmp_path)
    try:
        instance._box = (0.25, 0.25, 0.75, 0.75)
        instance._zoom_to(2.0)
        centre = instance._screen_point(0.5, 0.5)
        instance._crop_pan_start(
            SimpleNamespace(local_position=SimpleNamespace(x=centre[0], y=centre[1]))
        )
        assert instance._mode == "pan", instance._mode
        instance._zoom_to(1.0)
        instance._crop_pan_update(
            SimpleNamespace(
                local_position=SimpleNamespace(x=centre[0] - 20, y=centre[1])
            )
        )
        assert instance._mode == "pan", "أُعيد اختيار الوضع في أثناء السحب"
        instance._crop_pan_end(None)
    finally:
        library.close()


def test_opening_crop_on_a_vanished_photo_says_why(tmp_path: Path) -> None:
    """نقرة «قصّ» على صورة اختفت: تقول السبب، لا تفعل شيئاً بلا كلمة."""
    instance, library, entry = open_crop(tmp_path)
    try:
        said: list[str] = []
        instance._error = lambda message: said.append(message)
        entry.path.unlink()
        instance.show_crop(entry, return_to_detail=False)
        assert said, "لم يُقل للمستخدم شيئاً"
        # «تعذر» بلا شدّة: هي الكلمة التي يكتبها failure_text فعلاً، و«تعذّر»
        # في هذا الشرط لم تكن تُطابق شيئاً قط.
        assert "اختفى" in said[0] or "تعذر" in said[0], said[0]
    finally:
        library.close()
