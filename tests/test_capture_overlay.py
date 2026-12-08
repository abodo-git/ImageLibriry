"""طبقة الالتقاط: صورة مجمّدة، سحب، ثم مطابقة حقيقية من المكتبة.

ما يحرسه هذا الملف: أن السحب يُقرأ من المؤشر لا من أحداث الواجهة، وأن
المنطقة تُقتطع من الصورة المجمّدة (لا من الشاشة بعد السحب)، وأن كل فشل
يظهر كرسالة في الشريط لا كاستثناء.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from test_rotate_batch import FakePage
from test_tiles import patterned

import capture
import tiles
from core import Library
from ui.capture import BLANK, CaptureOverlay, share_text


@pytest.fixture()
def library(tmp_path: Path) -> Library:
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for seed in range(3):
        patterned(seed).save(tmp_path / "Data" / f"photo-{seed}.jpg", quality=92)
    opened = Library(root=tmp_path, scan_now=False)
    opened.scan()
    while opened.fill_missing_thumbs(50):
        pass
    yield opened
    opened.close()


@pytest.fixture()
def index(library: Library) -> tiles.TileIndex:
    built = tiles.TileIndex(library)
    built.index_all()
    return built


def desktop_with(photo: Image.Image) -> tuple[Image.Image, capture.Rect]:
    """شاشة 1200x850 فيها صورة المكتبة بنسبتها، ومستطيلها."""
    canvas = Image.new("RGB", (1200, 850), (245, 246, 251))
    width, height = photo.size
    scale = 400 / width
    size = (400, round(height * scale))
    canvas.paste(photo.resize(size), (100, 100))
    return canvas, capture.Rect(100, 100, size[0], size[1])


def overlay_for(index: tiles.TileIndex, desktop, pointer, **kwargs) -> CaptureOverlay:
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    instance = CaptureOverlay(
        FakePage(),
        index,
        desktop_provider=lambda: (desktop, layout),
        pointer_reader=pointer,
        **kwargs,
    )
    instance.start(autostart=False)
    return instance


def test_the_window_maps_between_desktop_pixels_and_window_points() -> None:
    mapper = capture.WindowMapper(600, 425, 1200, 850)
    assert mapper.to_window(1200, 850) == (600.0, 425.0)
    assert mapper.to_desktop(600, 425) == (1200, 850)
    mapped = mapper.window_rect(capture.Rect(100, 100, 200, 100))
    assert (mapped.left, mapped.top, mapped.width, mapped.height) == (50.0, 50.0, 100.0, 50.0)


def test_a_drag_over_a_photo_finds_it(index: tiles.TileIndex) -> None:
    photo = patterned(1)
    desktop, rect = desktop_with(photo)
    readings = iter(
        [
            (rect.left, rect.top, True),
            (rect.right - 40, rect.bottom - 30, True),
            (rect.right, rect.bottom, False),
        ]
    )
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    for _ in range(3):
        instance.tick()
    assert instance.results_box.visible
    assert instance.results.controls
    assert "نتيجة" in instance.status.value
    instance.stop()


def test_the_region_comes_from_the_frozen_image_not_the_screen(index: tiles.TileIndex) -> None:
    """لو صوّرنا بعد السحب لدخل مستطيل السحب في الصورة؛ هنا نقتطع من المجمّد."""
    photo = patterned(1)
    desktop, rect = desktop_with(photo)
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    instance.tick()
    instance.tick()
    assert instance.results_box.visible
    assert instance.tracker.finished
    instance.stop()


def test_a_region_of_one_colour_says_so(index: tiles.TileIndex) -> None:
    desktop, _rect = desktop_with(patterned(1))
    readings = iter([(700, 700, True), (900, 800, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    instance.tick()
    instance.tick()
    assert not instance.results_box.visible
    assert instance.status.value == capture.CaptureError.MESSAGES["flat"]
    instance.stop()


def test_a_textured_region_that_is_not_in_the_library_says_no_match(
    index: tiles.TileIndex,
) -> None:
    """منطقة فيها تفصيل لكنها ليست من صور المكتبة: لا مطابقة، لا تخمين."""
    from PIL import ImageDraw

    desktop, _rect = desktop_with(patterned(1))
    draw = ImageDraw.Draw(desktop)
    for step in range(0, 200, 9):
        draw.line([(700 + step, 700), (900, 800 - step)], fill=(20, 200, 90), width=2)
    readings = iter([(700, 700, True), (900, 800, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    instance.tick()
    instance.tick()
    assert not instance.results_box.visible
    assert instance.status.value == capture.CaptureError.MESSAGES["no_match"]
    instance.stop()


def test_the_index_being_built_stops_the_search(index: tiles.TileIndex) -> None:
    desktop, rect = desktop_with(patterned(1))
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None), indexing=lambda: True)
    instance.tick()
    instance.tick()
    assert instance.status.value == capture.CaptureError.MESSAGES["indexing"]
    instance.stop()


def test_a_failed_desktop_grab_is_a_message_in_the_bar(index: tiles.TileIndex) -> None:
    def broken():
        raise capture.CaptureError("grab_failed")

    instance = CaptureOverlay(FakePage(), index, desktop_provider=broken)
    root = instance.start(autostart=False)
    assert root is instance.root
    assert instance.status.value == capture.CaptureError.MESSAGES["grab_failed"]


def test_the_frozen_screen_travels_as_bytes_not_a_path(index: tiles.TileIndex) -> None:
    """مسار ويندوز يحمل شرطات مائلة عكسية فلا تُحمَّل الصورة، ويظهر حقل رمادي.

    كانت الصورة تُكتب في ملف ويُمرَّر مساره، ثم يُحذف عند الإغلاق. الآن تُسلَّم
    بايتات PNG، فلا مسار يُفسَّر ولا ملف يبقى على القرص.
    """
    desktop, _rect = desktop_with(patterned(1))
    closed: list[bool] = []
    instance = overlay_for(index, desktop, lambda: None)
    instance.on_close = lambda: closed.append(True)
    assert instance.image.src[:8] == b"\x89PNG\r\n\x1a\n"
    instance.stop()
    assert instance.image.src == b""
    assert closed == [True]


def test_the_overlay_is_sized_from_the_screen_not_from_the_image(index: tiles.TileIndex) -> None:
    """صورة أصغر من الشاشة لا تُصغّر السطح: المستخدم يسحب على الشاشة كلها."""
    small = Image.new("RGB", (600, 400), (245, 246, 251))
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    instance = CaptureOverlay(
        FakePage(),
        index,
        desktop_provider=lambda: (small, layout),
        pointer_reader=lambda: None,
    )
    root = instance.start(autostart=False)
    assert (root.width, root.height) == (1200.0, 850.0)


def test_a_blank_grab_is_named_and_leaves_the_screen_draggable(index: tiles.TileIndex) -> None:
    """تصوير رمادي: جملة صريحة، وبلا صورة، والسحب يبقى على الشاشة الحيّة."""
    grey = Image.new("RGB", (1200, 850), (98, 98, 100))
    instance = overlay_for(index, grey, lambda: None)
    assert instance.status.value == BLANK
    assert instance.image.src == b""
    assert (instance.root.width, instance.root.height) == (1200.0, 850.0)


class _StubbornWindow:
    """نافذة ترفض ملء الشاشة، كما رفضها ويندوز عنده (بقيت 1200x824)."""

    def __init__(self) -> None:
        object.__setattr__(self, "width", 1200)
        object.__setattr__(self, "height", 824)
        object.__setattr__(self, "left", 40)
        object.__setattr__(self, "top", 40)
        object.__setattr__(self, "visible", True)

    def __setattr__(self, name, value):
        if name == "full_screen":
            raise RuntimeError("no fullscreen here")
        object.__setattr__(self, name, value)


def test_a_window_that_refuses_fullscreen_is_still_made_screen_sized(
    index: tiles.TileIndex,
) -> None:
    """مقاس الإطار من الشاشة، والنافذة تُضبط عليه، لا العكس.

    ويندوز لم يُطبّق ملء الشاشة عنده، وكان الفرع الاحتياطي يستبدل مقاس الشاشة
    بمقاس النافذة (1200x824 عند تكبير 125% = 1500x1030 من شاشة 1920x1080).
    """
    desktop, _rect = desktop_with(patterned(1))
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    page = FakePage()
    page.window = _StubbornWindow()
    instance = CaptureOverlay(
        page,
        index,
        desktop_provider=lambda: (desktop, layout),
        pointer_reader=lambda: None,
    )
    root = instance.start(autostart=False)
    assert (root.width, root.height) == (1200.0, 850.0)
    assert (page.window.left, page.window.top) == (0, 0)
    assert (page.window.width, page.window.height) == (1200.0, 850.0)


def test_a_right_click_cancels_and_leaves_nothing_behind(index: tiles.TileIndex) -> None:
    """الزر الأيمن يُلغي، كما في البرنامج الذي يستخدمه: لا التقاط ولا أثر."""
    desktop, _rect = desktop_with(patterned(1))
    closed: list[bool] = []
    instance = overlay_for(index, desktop, lambda: None, cancel_reader=lambda: True)
    instance.on_close = lambda: closed.append(True)
    instance.tick()
    assert instance._cancelled is True
    assert closed == [True]


def test_the_hint_line_hides_itself(
    index: tiles.TileIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    """الشريط لا يبقى فوق ما ينظر إليه المستخدم: يختفي وحده بعد ثوانٍ."""
    monkeypatch.setattr("ui.capture.HINT_SECONDS", 0.05)
    desktop, _rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    assert instance.hint_bar.visible is True
    instance._start_hint_timer()
    time.sleep(0.3)
    assert instance.hint_bar.visible is False


def test_dpi_awareness_is_asked_for_and_reported_honestly() -> None:
    """النداء يُطلب قبل أي لمس للشاشة، ويقول ما حدث بدل أن يفترض النجاح."""
    mode = capture.set_dpi_awareness()
    assert isinstance(mode, str) and mode
    assert capture.right_button_down() in (True, False)


def test_a_pick_hands_the_path_back_and_closes(index: tiles.TileIndex) -> None:
    desktop, _rect = desktop_with(patterned(1))
    picked: list[str] = []
    instance = overlay_for(index, desktop, lambda: None, on_pick=picked.append)
    instance._pick("c1/photo-1.jpg")
    assert picked == ["c1/photo-1.jpg"]


@pytest.mark.parametrize(("share", "text"), [(1.0, "الصورة كاملة"), (0.5, "50%"), (0.25, "25%")])
def test_the_share_is_written_in_words(share: float, text: str) -> None:
    assert share_text(share) == text


def test_the_shot_is_taken_while_the_app_window_is_hidden(index: tiles.TileIndex) -> None:
    """البرنامج يخرج من الصورة قبل التقاطها، ويعود بعدها.

    الصورة كانت تُلتقط والنافذة ظاهرة، ثم تملأ الشاشة، فيرى المستخدم برنامجه
    بدل ما خلفه. المطلوب التقاط ما وراء النافذة، فتُخفى أولاً.
    """
    page = FakePage()
    page.window.visible = True
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    seen: list[bool] = []

    def provider():
        seen.append(not bool(getattr(page.window, "visible", True)))
        return Image.new("RGB", (1200, 850), (245, 246, 251)), layout

    instance = CaptureOverlay(
        page, index, desktop_provider=provider, pointer_reader=lambda: None
    )
    instance.start()
    deadline = time.time() + 5
    while instance.desktop is None and time.time() < deadline:
        time.sleep(0.02)
    try:
        assert seen == [True], "التُقطت الصورة والنافذة ظاهرة: البرنامج نفسه في الصورة"
        assert getattr(page.window, "visible", True) is True, "النافذة لم تعد بعد التصوير"
    finally:
        instance.stop()


def test_a_failed_shot_still_brings_the_window_back(index: tiles.TileIndex) -> None:
    """فشل التصوير لا يترك البرنامج مخفياً بلا طريق للعودة."""
    page = FakePage()
    page.window.visible = True

    def provider():
        raise capture.CaptureError("no_screen")

    instance = CaptureOverlay(
        page, index, desktop_provider=provider, pointer_reader=lambda: None
    )
    instance.start()
    deadline = time.time() + 5
    while instance.status.value == "أجهّز الشاشة…" and time.time() < deadline:
        time.sleep(0.02)
    assert getattr(page.window, "visible", True) is True, "بقيت النافذة مخفية بعد الفشل"
    assert instance.status.value, "لا رسالة تشرح الفشل"


def test_escape_cancels_the_capture_and_gives_the_screen_back(index: tiles.TileIndex) -> None:
    """Esc طريق خروج من أي لحظة: لا شيء يُلتقط، والشاشة تعود كما كانت."""
    page = FakePage()
    page.window.full_screen = False
    page.window.visible = True
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    closed: list[bool] = []
    instance = CaptureOverlay(
        page,
        index,
        desktop_provider=lambda: (Image.new("RGB", (1200, 850), (245, 246, 251)), layout),
        pointer_reader=lambda: None,
    )
    instance.on_close = lambda: closed.append(True)
    instance.start(autostart=False)
    assert page.window.full_screen is True, "الطبقة لم تُفتح أصلاً"
    instance.page.on_keyboard_event(SimpleNamespace(key="Escape"))
    assert closed == [True], "Esc لم يُغلق الطبقة"
    assert page.window.full_screen is False, "الشاشة لم تعد من ملء الشاشة"
    assert page.window.visible is True, "النافذة لم تعد ظاهرة"
    assert page.on_keyboard_event is None, "معالج المفاتيح بقي على الطبقة"


def test_escape_mid_drag_leaves_nothing_behind(index: tiles.TileIndex) -> None:
    """الإلغاء وسط السحب لا يترك نتيجة تُرسم على طبقة أُغلقت."""
    page = FakePage()
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    pointer = {"x": 100, "y": 100, "down": True}
    instance = CaptureOverlay(
        page,
        index,
        desktop_provider=lambda: (Image.new("RGB", (1200, 850), (245, 246, 251)), layout),
        pointer_reader=lambda: (pointer["x"], pointer["y"], pointer["down"]),
    )
    instance.start(autostart=False)
    instance.tick()
    before = instance.status.value
    instance.page.on_keyboard_event(SimpleNamespace(key="Escape"))
    instance.show(capture.Outcome("found", capture.Rect(100, 100, 200, 200), [], "", 0.5))
    assert instance.status.value == before, "رُسمت نتيجة بعد الإلغاء"
    assert instance.results_box.visible is False


def test_a_locked_frozen_image_does_not_break_the_close(
    index: tiles.TileIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ويندوز يمنع حذف ملف مفتوح: الإغلاق لا يرفع استثناء ولا يترك الشاشة معلّقة."""
    page = FakePage()
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    closed: list[bool] = []
    instance = CaptureOverlay(
        page,
        index,
        desktop_provider=lambda: (Image.new("RGB", (1200, 850), (245, 246, 251)), layout),
        pointer_reader=lambda: None,
    )
    instance.on_close = lambda: closed.append(True)
    instance.start(autostart=False)

    def locked(self, missing_ok: bool = False):
        raise PermissionError(32, "in use")

    monkeypatch.setattr(Path, "unlink", locked)
    instance.stop()
    assert closed == [True], "الإغلاق توقّف قبل إعادة الشاشة"
    assert page.window.full_screen is False
