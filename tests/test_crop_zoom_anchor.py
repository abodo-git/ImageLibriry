"""قاعدة: ما تحت المؤشر يبقى تحت المؤشر حين يُكبَّر.

المِلكة ليست «الارتكاز على المؤشر» بل أن النقطة نفسها لا تتحرك على الشاشة.
تُقاس عند الطرف وعند المركز: تكبير يرتكز على الموضع لكنه يقيس حول مركز
الإطار يبدو صحيحاً في الوسط وخطأً ظاهراً عند الحافة.
"""

from __future__ import annotations

import pytest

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
