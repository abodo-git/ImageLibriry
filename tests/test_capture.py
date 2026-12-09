"""الالتقاط: البكسل الفعلي، والترتيبات الغريبة، وكل فشل بسلوك مكتوب.

ما يحرسه هذا الملف: التكبير لا يغيّر المقاس الفعلي، والشاشة ذات الأصل السالب
تُحسب، والمنطقة الخارجة تُقصّ لا تُرفض، وكل فشل يعود بسبب مفهوم لا بانفجار.
"""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

import capture
from capture import Layout, Monitor, Rect


def textured(width: int, height: int) -> Image.Image:
    image = Image.new("RGB", (width, height), (30, 60, 90))
    draw = ImageDraw.Draw(image)
    for index in range(0, width, 17):
        draw.line([(index, 0), (width - index, height)], fill=(220, 200, 60), width=3)
    return image


def one_screen(scale: float = 1.0) -> Layout:
    return Layout([Monitor(0, 0, 1920, 1080, scale, True)])


def test_the_same_region_reads_smaller_at_a_higher_scale() -> None:
    region = Rect(0, 0, 1920, 1080)
    assert one_screen(1.0).logical_size(region) == (1920.0, 1080.0)
    assert one_screen(1.5).logical_size(region) == (1280.0, 720.0)
    assert one_screen(2.0).logical_size(region) == (960.0, 540.0)


def test_two_monitors_side_by_side_union() -> None:
    layout = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(1920, 0, 1920, 1080, 1.0)])
    assert layout.union() == (0, 0, 3840, 1080)


def test_a_monitor_above_has_a_negative_origin() -> None:
    layout = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(0, -1200, 1600, 1200, 1.25)])
    assert layout.union() == (-0, -1200, 1920, 2280)
    assert layout.scale_at(100, -500) == 1.25
    assert layout.monitor_at(100, 500) is not None


def test_a_monitor_on_the_left_has_a_negative_x() -> None:
    layout = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(-1600, 0, 1600, 900, 1.0)])
    assert layout.union()[0] == -1600
    assert layout.clamp(Rect(-2000, 0, 800, 400)) == Rect(-1600, 0, 400, 400)


def test_a_region_off_the_screen_is_clamped_not_refused() -> None:
    layout = one_screen()
    assert layout.clamp(Rect(-40, -30, 2400, 1400)) == Rect(0, 0, 1920, 1080)


def test_the_drag_tracker_starts_where_the_button_went_down() -> None:
    tracker = capture.DragTracker()
    assert tracker.feed(100, 100, True) is None
    rect = tracker.feed(400, 300, True)
    assert rect == Rect(100, 100, 300, 200)
    assert tracker.feed(400, 300, False) == Rect(100, 100, 300, 200)
    assert tracker.finished


def test_a_drag_from_corner_to_corner_normalizes() -> None:
    tracker = capture.DragTracker()
    tracker.feed(400, 300, True)
    assert tracker.feed(100, 100, True) == Rect(100, 100, 300, 200)


def test_two_monitors_are_refused_with_a_reason() -> None:
    """شاشتان: النافذة على واحدة، والصورة للاثنتين، فالمستطيل يقع خطأً."""
    layout = capture.Layout(
        [
            capture.Monitor(0, 0, 1920, 1080, primary=True),
            capture.Monitor(1920, 0, 1920, 1080),
        ]
    )
    reason = capture.unsupported_reason(layout)
    assert reason, "شاشتان مرّتا بلا رفض"
    assert "أكثر من شاشة" in reason


def test_one_screen_at_any_scale_is_supported() -> None:
    """شاشة واحدة مكبّرة تُحسب: معامل واحد معروف، لا سبب للرفض."""
    for scale in (1.0, 1.25, 1.5, 2.0):
        layout = capture.Layout([capture.Monitor(0, 0, 2560, 1440, scale=scale, primary=True)])
        assert capture.unsupported_reason(layout) is None, f"رُفضت شاشة واحدة بتكبير {scale}"


def test_the_drawn_rectangle_equals_the_pointer_rectangle_at_every_scale() -> None:
    """المستطيل المرسوم يقع على بكسل المؤشر نفسه من 100% إلى 200%.

    النافذة تُقاس بوحدات منطقية (بكسلات الشاشة ÷ المعامل)، والصورة ببكسلات
    فعلية؛ فالسحب يُقرأ ببكسلات ويُرسم بوحدات، والعودة تُعيده إلى ما كان.
    """
    for scale in (1.0, 1.25, 1.5, 2.0):
        width, height = 2560, 1440
        mapper = capture.WindowMapper(width / scale, height / scale, width, height)
        drag = capture.Rect(300, 200, 500, 500)
        drawn = mapper.window_rect(drag)
        # ما يُرسم بوحدات منطقية، ويظهر على الشاشة بضربه في المعامل
        assert drawn.left * scale == pytest.approx(drag.left)
        assert drawn.top * scale == pytest.approx(drag.top)
        assert drawn.width * scale == pytest.approx(drag.width)
        assert drawn.height * scale == pytest.approx(drag.height)
        back_left, back_top = mapper.to_desktop(drawn.left, drawn.top)
        back_right, back_bottom = mapper.to_desktop(
            drawn.left + drawn.width, drawn.top + drawn.height
        )
        assert (back_left, back_top) == (drag.left, drag.top)
        assert (back_right, back_bottom) == (drag.left + drag.width, drag.top + drag.height)


def test_one_screen_at_100_percent_is_supported() -> None:
    layout = capture.Layout([capture.Monitor(0, 0, 1920, 1080, primary=True)])
    assert capture.unsupported_reason(layout) is None


def test_the_work_area_falls_back_to_the_screen_bounds() -> None:
    """حين لا يعطي النظام مساحة عمل، المساحة هي الشاشة نفسها لا صفر."""
    monitor = capture.Monitor(0, 0, 1920, 1080, primary=True)
    assert monitor.work_area == (0, 0, 1920, 1080)


def test_a_reported_work_area_is_kept_as_it_came() -> None:
    """شريط مهام أسفل الشاشة: المساحة المتاحة أقصر من الشاشة، وتُحفظ كما هي."""
    monitor = capture.Monitor(0, 0, 1920, 1080, primary=True, work=(0, 0, 1920, 1040))
    assert monitor.work_area == (0, 0, 1920, 1040)
    assert (monitor.width, monitor.height) == (1920, 1080)
