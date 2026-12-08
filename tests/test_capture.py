"""الالتقاط: البكسل الفعلي، والترتيبات الغريبة، وكل فشل بسلوك مكتوب.

ما يحرسه هذا الملف: التكبير لا يغيّر المقاس الفعلي، والشاشة ذات الأصل السالب
تُحسب، والمنطقة الخارجة تُقصّ لا تُرفض، وكل فشل يعود بسبب مفهوم لا بانفجار.
"""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

import capture
import tiles
from capture import CaptureError, Layout, Monitor, Rect


def textured(width: int, height: int) -> Image.Image:
    image = Image.new("RGB", (width, height), (30, 60, 90))
    draw = ImageDraw.Draw(image)
    for index in range(0, width, 17):
        draw.line([(index, 0), (width - index, height)], fill=(220, 200, 60), width=3)
    return image


class FakeIndex:
    def search(self, image, limit: int = 24):  # noqa: ARG002
        return [tiles.RegionMatch("a.jpg", 0, 4, 0.93, 1.0)]


class EmptyIndex:
    def search(self, image, limit: int = 24):  # noqa: ARG002
        return []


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


@pytest.mark.parametrize(
    ("reason", "rect", "image"),
    [
        ("too_small", Rect(10, 10, 12, 12), None),
        ("flat", Rect(10, 10, 400, 300), (90, 90, 90)),
    ],
)
def test_a_region_that_cannot_be_searched_says_why(reason, rect, image) -> None:
    def grabber(chosen: Rect) -> Image.Image:
        if image is None:
            return textured(chosen.width, chosen.height)
        return Image.new("RGB", (chosen.width, chosen.height), image)

    outcome = capture.capture_and_search(one_screen(), rect, FakeIndex(), grabber=grabber)
    assert outcome.state == reason
    assert outcome.message


def test_a_failed_grab_is_a_reason_not_a_crash() -> None:
    def grabber(rect: Rect) -> Image.Image:  # noqa: ARG001
        raise OSError("الشاشة رفضت")

    outcome = capture.capture_and_search(
        one_screen(), Rect(10, 10, 400, 300), FakeIndex(), grabber=grabber
    )
    assert outcome.state == "grab_failed"


def test_a_wrong_size_from_the_system_is_a_failed_grab() -> None:
    outcome = capture.capture_and_search(
        one_screen(),
        Rect(10, 10, 400, 300),
        FakeIndex(),
        grabber=lambda rect: Image.new("RGB", (200, 150)),
    )
    assert outcome.state == "grab_failed"


def test_the_index_being_built_stops_before_the_grab() -> None:
    def grabber(rect: Rect) -> Image.Image:  # noqa: ARG001
        raise AssertionError("لا تصوير والفهرس قيد البناء")

    outcome = capture.capture_and_search(
        one_screen(), Rect(10, 10, 400, 300), FakeIndex(), grabber=grabber, indexing=True
    )
    assert outcome.state == "indexing"


def test_no_match_is_a_state_with_a_message() -> None:
    outcome = capture.capture_and_search(
        one_screen(),
        Rect(10, 10, 400, 300),
        EmptyIndex(),
        grabber=lambda rect: textured(rect.width, rect.height),
    )
    assert outcome.state == "no_match"
    assert outcome.message == CaptureError.MESSAGES["no_match"]


def test_a_found_region_carries_its_matches() -> None:
    outcome = capture.capture_and_search(
        one_screen(),
        Rect(10, 10, 400, 300),
        FakeIndex(),
        grabber=lambda rect: textured(rect.width, rect.height),
    )
    assert outcome.state == "found"
    assert outcome.matches[0].rel_path == "a.jpg"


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
