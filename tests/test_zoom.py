"""قاعدة: التكبير يثبّت نقطة، والسحب لا يُظهر فراغاً، والتصغير إلى 1x يمحو الإزاحة.

تُقاس على الصنف نفسه لا على شاشة بعينها، لأن الرياضيات صارت مشتركة بين شاشة
القص وشاشة التفاصيل: خطأ هنا يظهر في الشاشتين.

كل اختبار هنا يسقط لو كبّر أحدهم حول مركز النافذة بدل نقطة الارتكاز، أو سمح
بسحب الصورة خارج حدودها.
"""

from __future__ import annotations

import pytest

from ui.zoom import ZoomPane


class Pane(ZoomPane):
    """مضيف بسيط: يضع دالة رسمه كما تفعل الشاشتان، ويعدّ كم مرة رُسم."""

    def __init__(self, fit=(400, 300), viewport=(400, 300)) -> None:
        self._reset_zoom(fit, viewport)
        self.draws = 0
        self._zoom_redraw = self._count

    def _count(self) -> None:
        self.draws += 1


def test_zoom_holds_its_anchor_point_still_on_screen() -> None:
    """مركز الإطار أو مؤشر الفأرة يبقى في مكانه بالبكسل، لا مركز النافذة."""
    for anchor in [(0.5, 0.5), (0.225, 0.275), (0.9, 0.1), (0.05, 0.95)]:
        pane = Pane()
        before = pane._screen_point(*anchor)
        pane._zoom_to(3.0, anchor)
        after = pane._screen_point(*anchor)
        assert abs(before[0] - after[0]) < 1e-6, (anchor, before, after)
        assert abs(before[1] - after[1]) < 1e-6, (anchor, before, after)


def test_a_screen_that_forgets_to_set_its_redraw_fails_loudly() -> None:
    """تغيير حالة بلا رسم لا يمرّ صامتاً: هذا ما يجعل الصورة لا تتحرك مع الزوم."""
    pane = ZoomPane()
    pane._reset_zoom((400, 300), (400, 300))
    with pytest.raises(NotImplementedError):
        pane._zoom_to(2.0)


def test_zoom_stops_at_one_x_and_at_the_ceiling() -> None:
    pane = Pane()
    pane._zoom_to(0.2)
    assert pane._zoom == 1.0
    pane._zoom_to(99.0)
    assert pane._zoom == ZoomPane.ZOOM_MAX


def test_panning_at_one_x_does_nothing() -> None:
    """عند 1x الصورة تساوي النافذة، فلا شيء لتسحبه."""
    pane = Pane()
    pane._pan_to(120, -80)
    assert pane._offset == [0.0, 0.0]


def test_a_panned_zoom_never_exposes_a_gap() -> None:
    """السحب بعيداً في أي اتجاه يبقى داخل حدود الصورة: لا فراغ بجانبها."""
    pane = Pane()
    pane._zoom_to(2.0)
    for x, y in [(9000, 9000), (-9000, -9000), (0, -9000), (9000, 0)]:
        pane._pan_to(x, y)
        width, height = pane._image_screen_size()
        assert 400 - width - 0.001 <= pane._offset[0] <= 0.001, pane._offset
        assert 300 - height - 0.001 <= pane._offset[1] <= 0.001, pane._offset


def test_screen_and_image_points_are_inverses() -> None:
    pane = Pane()
    pane._zoom_to(2.5)
    pane._pan_to(-40, -30)
    for nx, ny in [(0.0, 0.0), (0.5, 0.5), (0.33, 0.77), (1.0, 1.0)]:
        px, py = pane._screen_point(nx, ny)
        back = pane._image_point(px, py)
        assert abs(back[0] - nx) < 1e-6 and abs(back[1] - ny) < 1e-6


def test_points_outside_the_image_are_clipped_to_its_edges() -> None:
    pane = Pane()
    pane._zoom_to(2.0)
    assert pane._image_point(-500, -500) == (0.0, 0.0)
    assert pane._image_point(9000, 9000) == (1.0, 1.0)


def test_reset_returns_to_one_x_and_no_offset() -> None:
    pane = Pane()
    pane._zoom_to(4.0)
    pane._pan_to(-50, -50)
    pane._reset_zoom_view()
    assert (pane._zoom, pane._offset) == (1.0, [0.0, 0.0])
    pane._zoom_to(2.0)
    pane._reset_zoom((400, 300), (400, 300))
    assert (pane._zoom, pane._offset) == (1.0, [0.0, 0.0])


def test_every_view_change_repaints() -> None:
    """حالة تتغيّر بلا رسم = شاشة تعرض شيئاً غير الذي تحسبه."""
    pane = Pane()
    assert pane.draws == 0
    pane._zoom_to(2.0)
    assert pane.draws == 1
    pane._pan_to(-10, -10)
    assert pane.draws == 2
    pane._reset_zoom_view()
    assert pane.draws == 3
