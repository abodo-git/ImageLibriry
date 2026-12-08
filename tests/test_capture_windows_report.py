# ruff: noqa: F811
"""ما أبلغ عنه ويندوز في v0.1.37: صورة بيضاء، وشاشة لا تعود، وضغطة تمرّ.

سجله: التصوير نجح بلون واحد أبيض، والبحث قال «لون واحد»، ثم لا سطر إغلاق
ولا حجم ملف. أي أن الطبقة بقيت بلا مخرج. كل اختبار هنا يسقط على ذلك
السلوك القديم.
"""

from __future__ import annotations

import threading

import pytest
from PIL import Image
from test_capture_overlay import (  # noqa: F401
    desktop_with,
    index,
    library,
    overlay_for,
    patterned,
    settle,
)

import capture
from ui.capture import CAPTURE_CLEAR, CaptureOverlay


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ui.capture.HIDE_SETTLE_SECONDS", 0)


def drag(instance: CaptureOverlay, rect: capture.Rect) -> None:
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance.pointer_reader = lambda: next(readings, None)
    instance.tick()
    instance.tick()
    settle(instance)


def test_a_uniform_grab_is_a_failure_that_closes_the_overlay(index) -> None:
    """الصورة البيضاء لا يُبحث بها، والطبقة تُغلق بجملة تصل."""
    desktop, rect = desktop_with(patterned(1))
    white = Image.new("RGB", (rect.width, rect.height), (255, 255, 255))
    instance = overlay_for(index, desktop, lambda: None, region_grabber=lambda _r: white)
    closed: list[bool] = []
    instance.on_close = lambda: closed.append(True)
    drag(instance, rect)
    assert closed == [True]
    assert "لون واحد" in instance.close_note


def test_a_grab_that_is_uniform_once_is_retried_after_the_layer_goes(index) -> None:
    desktop, rect = desktop_with(patterned(1))
    calls: list[int] = []
    white = Image.new("RGB", (rect.width, rect.height), (255, 255, 255))

    def grabber(r):
        calls.append(1)
        if len(calls) == 1:
            return white
        return desktop.crop((r.left, r.top, r.right, r.bottom))

    instance = overlay_for(index, desktop, lambda: None, region_grabber=grabber)
    drag(instance, rect)
    assert len(calls) == 2
    assert instance.close_note == "" or "لون واحد" not in instance.close_note


def test_the_window_is_hidden_on_the_ui_thread_before_the_grab(index) -> None:
    """الإخفاء من خيط القراءة لا يصل إلى الشاشة: كان التصوير يلتقط الطبقة."""
    desktop, rect = desktop_with(patterned(1))
    order: list[str] = []
    ui_thread = threading.current_thread()

    def hide_runner(callback) -> None:
        # ما يلمس الشاشة يُنفَّذ هنا، على «خيط الواجهة»، لا على خيط الاستدعاء.
        order.append("ui")
        callback()

    def grabber(r):
        order.append("grab")
        assert threading.current_thread() is not ui_thread
        return desktop.crop((r.left, r.top, r.right, r.bottom))

    instance = overlay_for(
        index, desktop, lambda: None, region_grabber=grabber, on_ui=hide_runner
    )
    drag(instance, rect)
    assert instance.page.window.visible is True or "grab" in order
    assert order.index("ui") < order.index("grab")


def test_the_grab_waits_for_the_hide_to_be_confirmed(index, monkeypatch) -> None:
    """تصوير قبل تأكيد الإخفاء هو الصورة البيضاء نفسها."""
    desktop, rect = desktop_with(patterned(1))
    held: list = []
    grabbed = threading.Event()

    def deferred(callback) -> None:
        held.append(callback)  # الواجهة لم تنفّذ الإخفاء بعد

    def grabber(r):
        grabbed.set()
        return desktop.crop((r.left, r.top, r.right, r.bottom))

    instance = overlay_for(
        index, desktop, lambda: None, region_grabber=grabber, on_ui=deferred
    )
    readings = iter([(rect.left, rect.top, True), (rect.right, rect.bottom, False)])
    instance.pointer_reader = lambda: next(readings, None)
    instance.tick()
    instance.tick()
    assert not grabbed.wait(0.3), "صُوّر قبل أن تُخفى النافذة"
    held[0]()  # الآن تُخفى
    assert grabbed.wait(3)
    settle(instance)


def test_an_exception_after_the_grab_still_closes(index, monkeypatch) -> None:
    desktop, rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    monkeypatch.setattr(capture, "capture_and_search", lambda *a, **k: 1 / 0)
    closed: list[bool] = []
    instance.on_close = lambda: closed.append(True)
    drag(instance, rect)
    assert closed == [True]
    assert instance.close_note


def test_the_watchdog_closes_an_overlay_nothing_answered(index, monkeypatch) -> None:
    desktop, rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    closed: list[bool] = []
    instance.on_close = lambda: closed.append(True)
    instance._watchdog_fired()
    assert closed == [True]
    assert instance.close_note


def test_right_click_still_exits_after_the_drag_ended(index) -> None:
    """مخرج لا يعمل إلا قبل السحب يترك من أنهى سحبه بلا مخرج."""
    desktop, rect = desktop_with(patterned(1))
    instance = overlay_for(index, desktop, lambda: None)
    instance.tracker.finished = True
    instance.cancel_reader = lambda: True
    closed: list[bool] = []
    instance.on_close = lambda: closed.append(True)
    instance.tick()
    assert closed == [True]


def test_the_overlay_is_not_fully_transparent(index) -> None:
    """ألفا صفر يمرّر الفأر إلى ما تحته؛ أقل شيء مرئي لا يمرّره."""
    assert CAPTURE_CLEAR.startswith("#01")
    assert not CAPTURE_CLEAR.startswith("#00")
