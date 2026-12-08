"""قاعدة: ما تحت المؤشر يبقى تحت المؤشر حين يُكبَّر.

المِلكة ليست «الارتكاز على المؤشر» بل أن النقطة نفسها لا تتحرك على الشاشة.
تُقاس عند الطرف وعند المركز: تكبير يرتكز على الموضع لكنه يقيس حول مركز
الإطار يبدو صحيحاً في الوسط وخطأً ظاهراً عند الحافة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.zoom import ZoomPane


class Pane(ZoomPane):
    """أقل شاشة تكفي: لا واجهة، فقط هندسة التكبير."""

    def __init__(self) -> None:
        self._zoom = 1.0
        self._offset = [0.0, 0.0]
        self._reset_zoom((400.0, 300.0), (400.0, 300.0))

    def _redraw(self) -> None:
        pass


@pytest.mark.parametrize("anchor", [(0.05, 0.05), (0.5, 0.5), (0.95, 0.95)])
def test_the_point_under_the_anchor_stays_put(anchor: tuple[float, float]) -> None:
    pane = Pane()
    before = pane._screen_point(*anchor)
    pane._zoom_to(2.5, anchor)
    after = pane._screen_point(*anchor)
    assert after == pytest.approx(before, abs=0.5), (
        f"النقطة تحركت {before} -> {after} عند الارتكاز {anchor}"
    )


def test_the_crop_screen_anchors_on_the_pointer_not_the_box_centre() -> None:
    from ui.crop import CropScreen

    assert hasattr(CropScreen, "_crop_scroll"), "لا عجلة تكبير في شاشة القص"
    assert hasattr(CropScreen, "_crop_anchor")


def test_anchoring_on_the_box_centre_moves_what_is_under_the_pointer() -> None:
    """ما كانت شاشة القص تفعله: ارتكاز على المركز، فينزلق ما تحت المؤشر."""
    pane = Pane()
    pointer = (0.8, 0.2)
    before = pane._screen_point(*pointer)
    pane._zoom_to(2.5, (0.5, 0.5))
    after = pane._screen_point(*pointer)
    assert abs(after[0] - before[0]) > 1.0 or abs(after[1] - before[1]) > 1.0, (
        "الارتكاز على المركز لم يحرّك شيئاً، فالاختبار لا يقيس ما يدّعيه"
    )


def wheel(x: float, y: float, delta: float) -> ft.ScrollEvent:
    """حدث عجلة بالشكل الذي يسلّمه flet فعلاً: scroll_delta وlocal_position."""
    return ft.ScrollEvent(
        name="scroll",
        control=None,
        data="",
        local_position=ft.Offset(x=x, y=y),
        global_position=ft.Offset(x=x, y=y),
        scroll_delta=ft.Offset(x=0.0, y=delta),
    )


def test_the_crop_wheel_uses_the_real_event_fields(
    tmp_path: Path, monkeypatch
) -> None:
    """العجلة في شاشة القص: حدث flet حقيقي، لا شكل مخترع.

    الاختبار الذي كان هنا تحقّق أن للشاشة دالة ``_crop_scroll``، فمرّ وهي تقرأ
    ``scroll_delta_y`` - اسم ليس على ``ScrollEvent`` إطلاقاً. النتيجة أن العجلة
    لم تفعل شيئاً في البرنامج من يومها.
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    Image.new("RGB", (1600, 1000), (40, 90, 140)).save(
        folder / "2026-09-01_101010.jpg"
    )
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.open_single_crop(library.all_entries()[0], return_to_detail=False)
    try:
        point = app._screen_point(0.3, 0.3)
        under = app._image_point(*point)
        app._crop_scroll(wheel(point[0], point[1], -1.0))
        assert app._zoom > 1.0, "العجلة لا تكبّر: الحدث يُقرأ بأسماء ليست عليه"
        after = app._screen_point(*under)
        assert abs(after[0] - point[0]) < 1e-6, (point, after)
        assert abs(after[1] - point[1]) < 1e-6, (point, after)
    finally:
        app.thumbs.stop()
        library.close()
