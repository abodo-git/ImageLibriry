"""قاعدة: صورة التفاصيل تُكبَّر حول ما تحت المؤشر، وتُسحب بلا فراغ، وتُصفَّر
حين تُفتح صورة أخرى - ولا تعود إلى 1x حين تصل المعاينة الكاملة في الخلف.

لماذا هذه القاعدة: الشاشة تعيد بناء نفسها حين تصير المعاينة جاهزة، ومن كبّر
ليقرأ تفصيلاً صغيراً كان يعود إلى الحجم الكامل في منتصف القراءة بلا سبب.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def library_with(count: int, tmp_path: Path, size=(1600, 1000)) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", size, (40 + index * 30, 90, 140)).save(
            folder / f"2026-09-0{index + 1}_101010.jpg"
        )
    return Library(root=tmp_path)


def open_detail(library: Library, entry_index: int = 0):
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entry = library.all_entries()[entry_index]
    instance.show_detail(entry)
    return instance, entry


def finish(instance, library: Library) -> None:
    instance.thumbs.stop()
    library.close()


def test_the_photo_starts_filling_its_window(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        width, height = instance._fit_size
        assert instance.detail_image.width == width
        assert instance.detail_image.height == height
        assert instance._offset == [0.0, 0.0]
        assert instance.detail_zoom_label.value == "×1"
    finally:
        finish(instance, library)


def test_zoom_holds_what_is_under_the_pointer(tmp_path: Path, monkeypatch) -> None:
    """الزر يكبّر حول المؤشر، لا حول مركز الصورة."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        width, height = instance._fit_size
        instance._detail_pointer = (width * 0.3, height * 0.35)
        under = instance._image_point(*instance._detail_pointer)
        before = instance._screen_point(*under)
        instance._detail_zoom_in()
        after = instance._screen_point(*under)
        assert abs(before[0] - after[0]) < 1e-6, (before, after)
        assert abs(before[1] - after[1]) < 1e-6, (before, after)
        assert instance._zoom > 1.0
    finally:
        finish(instance, library)


def test_the_image_on_screen_follows_the_zoom(tmp_path: Path, monkeypatch) -> None:
    """التحكّم المزروع: لو تغيّرت الحالة ولم يُرسم، بقيت الصورة بحجم 1x."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        one_x = instance.detail_image.width
        instance._detail_zoom_in()
        expected_width, expected_height = instance._image_screen_size()
        assert instance.detail_image.width == expected_width > one_x
        assert instance.detail_image.height == expected_height
        assert instance.detail_zoom_label.value == "×1.25"
        assert instance.detail_zoom_hint.value != ""
    finally:
        finish(instance, library)


def test_panning_moves_the_photo_and_never_shows_a_gap(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._zoom_to(4.0)
        before = list(instance._offset)
        instance._detail_pan_start(
            SimpleNamespace(local_position=SimpleNamespace(x=300, y=200))
        )
        instance._detail_pan_update(
            SimpleNamespace(local_position=SimpleNamespace(x=100, y=60))
        )
        instance._detail_pan_end(None)
        width, height = instance._image_screen_size()
        # الصورة تتحرك بمقدار السحب نفسه: -200 و-140 بكسل من موضعها المكبَّر
        assert instance._offset[0] == before[0] - 200
        assert instance._offset[1] == before[1] - 140
        view_width, view_height = instance._fit_size
        assert view_width - width - 0.001 <= instance._offset[0] <= 0.001
        assert view_height - height - 0.001 <= instance._offset[1] <= 0.001
    finally:
        finish(instance, library)


def test_panning_at_one_x_does_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._detail_pan_start(
            SimpleNamespace(local_position=SimpleNamespace(x=300, y=200))
        )
        instance._detail_pan_update(
            SimpleNamespace(local_position=SimpleNamespace(x=10, y=10))
        )
        assert instance._offset == [0.0, 0.0]
    finally:
        finish(instance, library)


def test_the_wheel_zooms_around_the_pointer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        width, height = instance._fit_size
        instance._detail_scroll(
            SimpleNamespace(scroll_delta_y=-1, local_x=width * 0.3, local_y=height * 0.3)
        )
        assert instance._zoom > 1.0
        zoomed_in = instance._zoom
        instance._detail_scroll(
            SimpleNamespace(scroll_delta_y=1, local_x=width * 0.3, local_y=height * 0.3)
        )
        assert instance._zoom < zoomed_in
    finally:
        finish(instance, library)


def test_the_whole_photo_comes_back_with_one_press(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        instance._detail_zoom_fit()
        assert instance._zoom == 1.0
        assert instance._offset == [0.0, 0.0]
        assert instance.detail_image.width == instance._fit_size[0]
        assert instance.detail_zoom_hint.value == ""
    finally:
        finish(instance, library)


def test_another_photo_starts_at_one_x_but_the_same_photo_keeps_its_zoom(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(2, tmp_path)
    instance, first = open_detail(library)
    try:
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        kept = instance._zoom
        # المعاينة الكاملة تصل فتُعاد الشاشة على الصورة نفسها: التكبير يبقى
        instance.show_detail(first)
        assert instance._zoom == kept
        second = library.all_entries()[1]
        instance.show_detail(second)
        assert instance._zoom == 1.0
        assert instance._offset == [0.0, 0.0]
    finally:
        finish(instance, library)
