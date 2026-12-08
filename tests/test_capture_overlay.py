"""طبقة الالتقاط: نافذة شفافة، سحب على الشاشة، ثم مطابقة حقيقية من المكتبة.

ما يحرسه هذا الملف: أن السحب يُقرأ من المؤشر لا من أحداث الواجهة، وأن
المنطقة تُصوَّر من الشاشة بعد خروج الطبقة (لا قبله)، وأن كل فشل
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
from ui.capture import UNIFORM_FAILURE, CaptureOverlay, share_text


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
        # المنطقة تُصوَّر من "الشاشة" وقت الإفلات: هنا هي الصورة المزروعة.
        region_grabber=kwargs.pop(
            "region_grabber",
            lambda rect: desktop.crop(
                (rect.left, rect.top, rect.right, rect.bottom)
            ),
        ),
        **kwargs,
    )
    instance.start(autostart=False)
    return instance


@pytest.fixture(autouse=True)
def _no_hide_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """الانتظار بعد الإخفاء حقيقي على الشاشة، وبلا معنى في الاختبار."""
    monkeypatch.setattr("ui.capture.HIDE_SETTLE_SECONDS", 0)


def settle(instance: CaptureOverlay) -> None:
    """ينتظر خيط التصوير: التصوير يحدث بعد خروج الطبقة، لا في tick."""
    thread = getattr(instance, "_grab_thread", None)
    if thread is not None:
        thread.join(5)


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
    settle(instance)
    assert instance.results_box.visible
    assert instance.results.controls
    assert "نتيجة" in instance.status.value
    instance.stop()


def test_the_region_is_grabbed_after_the_overlay_is_gone(index: tiles.TileIndex) -> None:
    """لو صوّرنا بعد السحب لدخل مستطيل السحب في الصورة؛ هنا نقتطع من المجمّد."""
    photo = patterned(1)
    desktop, rect = desktop_with(photo)
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    instance.tick()
    instance.tick()
    settle(instance)
    assert instance.results_box.visible
    assert instance.tracker.finished
    instance.stop()


def test_a_region_of_one_colour_says_so(index: tiles.TileIndex) -> None:
    desktop, _rect = desktop_with(patterned(1))
    readings = iter([(700, 700, True), (900, 800, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None))
    instance.tick()
    instance.tick()
    settle(instance)
    assert not instance.results_box.visible
    assert instance.close_note in {
        capture.CaptureError.MESSAGES["flat"],
        UNIFORM_FAILURE,
    }
    assert instance._stop.is_set(), "الطبقة بقيت بعد فشل بلا مخرج"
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
    settle(instance)
    assert not instance.results_box.visible
    assert instance.close_note == capture.CaptureError.MESSAGES["no_match"]
    assert instance._stop.is_set(), "الطبقة بقيت بعد فشل بلا مخرج"
    instance.stop()


def test_the_index_being_built_stops_the_search(index: tiles.TileIndex) -> None:
    desktop, rect = desktop_with(patterned(1))
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None), indexing=lambda: True)
    instance.tick()
    instance.tick()
    settle(instance)
    assert instance.close_note == capture.CaptureError.MESSAGES["indexing"]
    assert instance._stop.is_set(), "الطبقة بقيت بعد فشل بلا مخرج"
    instance.stop()


def test_a_failed_desktop_grab_is_a_message_in_the_bar(index: tiles.TileIndex) -> None:
    def broken():
        raise capture.CaptureError("grab_failed")

    instance = CaptureOverlay(FakePage(), index, desktop_provider=broken)
    root = instance.start(autostart=False)
    assert root is instance.root
    assert instance.status.value == capture.CaptureError.MESSAGES["grab_failed"]


def test_the_overlay_holds_no_image(index: tiles.TileIndex) -> None:
    """لا صورة أمام سطح مكتبه: النافذة شفافة، وما يُرسم هو المستطيل وحده."""
    desktop, _rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    assert not hasattr(instance, "image")
    assert instance.page.bgcolor == "#01000000"
    assert instance.page.window.bgcolor == "#01000000"


def test_a_failed_region_grab_is_named_in_the_bar(index: tiles.TileIndex) -> None:
    """تصوير فاشل وقت الإفلات: جملة صريحة، ولا شيء يُبحث فيه."""

    def broken(_rect):
        raise capture.CaptureError("grab_failed")

    desktop, rect = desktop_with(patterned(1))
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(
        index, desktop, lambda: next(readings, None), region_grabber=broken
    )
    instance.tick()
    instance.tick()
    settle(instance)
    assert instance.close_note == capture.CaptureError.MESSAGES["grab_failed"]
    assert instance._stop.is_set(), "الطبقة بقيت بعد فشل بلا مخرج"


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


def test_the_hint_line_carries_the_version(index: tiles.TileIndex) -> None:
    """النسخة في الشريط: تُقرأ من الشاشة وحدها، بلا سؤال عن أي بناء هو."""
    import version as version_module

    desktop, _rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    texts = [
        control.value
        for control in instance.hint_bar.content.controls
        if hasattr(control, "value")
    ]
    assert f"v{version_module.VERSION}" in texts


def test_the_overlay_records_what_it_did_in_numbers(
    index: tiles.TileIndex, tmp_path
) -> None:
    """السجل يقول ما حاولت الطبقة، وكم أخذت، وما أعاده التصوير — بالأرقام."""
    import recorder as recorder_module

    log = recorder_module.Recorder(tmp_path / "capture.log")
    photo = patterned(1)
    desktop, rect = desktop_with(photo)
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance = overlay_for(index, desktop, lambda: next(readings, None), recorder=log)
    instance.tick()
    instance.tick()
    settle(instance)
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert "step: overlay_open" in text
    assert "union=1200x850" in text
    assert "event: drag_start" in text
    assert "pointer=" in text and "computed=" in text
    assert "event: drag_end" in text
    assert "step: grab" in text and "spread=" in text
    assert "step: search" in text
    assert "gap: drag_end_to_result" in text


def test_the_log_path_is_shown_and_selectable(index: tiles.TileIndex, tmp_path) -> None:
    """المسار على الشاشة، قابلاً للنسخ: وإلا بقي الملف بلا من يرسله."""
    import recorder as recorder_module

    log = recorder_module.Recorder(tmp_path / "capture.log")
    desktop, _rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None, recorder=log)
    assert instance.log_line.selectable is True
    assert str(tmp_path / "capture.log") in instance.log_line.value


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


