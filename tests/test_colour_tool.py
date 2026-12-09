"""مقارنة لونين أو أكثر: المقياس نفسه الذي في الترابط اللوني، لا مقياس ثانٍ.

القاعدة التي تجعل الرقم هنا يعني ما يعنيه هناك: اللون الواحد يُكتب بصمة 4x4
موحّدة، والمسافة تُحسب بالدالة نفسها التي تقارن الصور.
"""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

import core
from core import colour_distance, colour_signature_of


def solid(rgb: tuple[int, int, int]) -> Image.Image:
    return Image.new("RGB", (40, 40), rgb)


def test_the_same_colour_is_zero_apart() -> None:
    one = core.colour_signature_rgb((200, 60, 60))
    two = core.colour_signature_rgb((200, 60, 60))
    assert colour_distance(one, two) == 0.0


def test_a_picked_colour_scores_exactly_like_a_solid_photo() -> None:
    """بصمة اللون الواحد = بصمة صورة بلون واحد: لا تعريف ثانٍ للمسافة."""
    left, right = (200, 60, 60), (200, 70, 65)
    picked = colour_distance(
        core.colour_signature_rgb(left), core.colour_signature_rgb(right)
    )
    photographed = colour_distance(
        colour_signature_of(solid(left)), colour_signature_of(solid(right))
    )
    assert picked == pytest.approx(photographed, abs=1e-9)


def test_the_numbers_land_on_the_linking_scale() -> None:
    """قريب داخل 10، وبعيد خارج 40: نفس حدود شريط «حد التشابه»."""
    base = core.colour_signature_rgb((200, 60, 60))
    near = core.colour_signature_rgb((200, 70, 65))
    far = core.colour_signature_rgb((40, 90, 200))
    assert 0 < colour_distance(base, near) <= 10
    assert colour_distance(base, far) > 40


def test_a_pick_reads_the_mean_of_what_was_dragged() -> None:
    """نصف أحمر ونصف أزرق: اللون المقروء متوسطهما، لا لون الزاوية."""
    image = Image.new("RGB", (40, 40), (200, 0, 0))
    ImageDraw.Draw(image).rectangle([20, 0, 39, 39], fill=(0, 0, 200))
    mean = core.mean_rgb(image)
    assert mean[0] == pytest.approx(100, abs=2)
    assert mean[2] == pytest.approx(100, abs=2)


def test_a_gradient_reads_its_middle_not_its_edge() -> None:
    image = Image.new("RGB", (40, 40))
    draw = ImageDraw.Draw(image)
    for x in range(40):
        draw.line([(x, 0), (x, 40)], fill=(x * 6, 0, 0))
    mean = core.mean_rgb(image)
    assert 100 <= mean[0] <= 140


def test_the_tool_compares_every_square_to_the_reference() -> None:
    tool = core.ColourTool()
    tool.set(0, (200, 60, 60))
    tool.set(1, (200, 70, 65))
    tool.add((40, 90, 200))
    distances = dict(tool.comparisons())
    assert distances[0] == 0.0
    assert 0 < distances[1] <= 10
    assert distances[2] > 40


def test_any_square_can_be_the_reference_and_the_numbers_follow() -> None:
    tool = core.ColourTool()
    tool.set(0, (200, 60, 60))
    tool.set(1, (40, 90, 200))
    before = dict(tool.comparisons())
    tool.set_reference(1)
    after = dict(tool.comparisons())
    assert before[0] == 0.0 and after[1] == 0.0
    assert before[1] > 40 and after[0] > 40
    assert tool.reference == 1


def test_removing_the_reference_hands_it_to_the_first_remaining_square() -> None:
    tool = core.ColourTool()
    tool.set(0, (200, 60, 60))
    tool.set(1, (200, 70, 65))
    tool.set_reference(1)
    tool.remove(1)
    assert tool.reference == 0
    assert [index for index, _distance in tool.comparisons()] == [0]


def test_adding_a_square_compares_it_to_the_reference_at_once() -> None:
    tool = core.ColourTool()
    tool.set(0, (200, 60, 60))
    tool.set_reference(0)
    tool.add((200, 70, 65))
    assert len(tool.squares) == 3
    assert dict(tool.comparisons())[2] <= 10


def test_every_square_shows_its_own_hex_and_rgb() -> None:
    tool = core.ColourTool()
    tool.set(0, (200, 60, 60))
    square = tool.squares[0]
    assert square.hex == "#C83C3C"
    assert square.rgb == (200, 60, 60)
    assert square.rgb_text == "200, 60, 60"


def test_a_pick_reads_the_pixel_under_the_pointer() -> None:
    """بكسل واحد: اللون الذي تحت المؤشر، لا متوسط منطقة."""
    import capture

    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    seen: list[tuple[int, int, int, int]] = []

    def grabber(rect):
        seen.append((rect.left, rect.top, rect.width, rect.height))
        return Image.new("RGB", (1, 1), (17, 34, 51))

    rgb, message = capture.pick_colour(layout, (300, 400), grabber=grabber)
    assert message == ""
    assert rgb == (17, 34, 51)
    assert seen == [(300, 400, 1, 1)], "الالتقاط لم يقرأ بكسبل واحد عند النقطة"


def test_a_pick_of_a_flat_area_is_a_colour_not_a_refusal() -> None:
    """لا فحص «لون واحد»: المنطقة الملونة كلها لون واحد تُقرأ لوناً."""
    import capture

    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    rgb, message = capture.pick_colour(
        layout, (10, 10), grabber=lambda _rect: Image.new("RGB", (1, 1), (255, 255, 255))
    )
    assert message == ""
    assert rgb == (255, 255, 255)


def test_a_failed_pick_is_a_sentence_not_a_crash() -> None:
    import capture

    def broken(_rect):
        raise capture.CaptureError("grab_failed")

    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    rgb, message = capture.pick_colour(layout, (100, 100), grabber=broken)
    assert rgb is None
    assert message == capture.CaptureError.MESSAGES["grab_failed"]
