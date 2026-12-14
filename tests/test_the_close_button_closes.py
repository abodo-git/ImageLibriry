"""زر «إغلاق» في حوار «البرنامج يعمل بالفعل» يُغلق فعلاً.

`Window.close` في Flet دالة غير متزامنة. وكانت تُنادى بلا انتظار داخل
`on_click`، فيُبنى كائن coroutine ويُسقط: الزر لا يفعل شيئاً. ومن فتح البرنامج
مرتين رأى حواراً بزر لا يعمل، ولا يعرف أن عليه أن يغلق النافذة من زر النظام.

الاختبار يمشي في طريق الإقلاع نفسه (قفل النسخة الثانية يفشل)، ويأخذ الحوار
المعروض، ويضغط زرّه، ويقيس أن أمر الإغلاق وصل إلى الحلقة — لا أنه «نُودي».
"""

from __future__ import annotations

import inspect

import flet as ft
import pytest

import main as app_module


class FakeWindow:
    def __init__(self) -> None:
        self.closed = 0

    async def close(self) -> None:
        self.closed += 1


class FakePage:
    def __init__(self) -> None:
        self.window = FakeWindow()
        self.tasks: list[object] = []
        self.dialogs: list[ft.Control] = []
        self.title = ""

    def run_task(self, handler, *args, **kwargs):
        self.tasks.append(handler)

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)


def walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


@pytest.fixture()
def second_instance(monkeypatch):
    """قفل مشغول: الإقلاع يمرّ في طريق «البرنامج يعمل بالفعل»."""

    class BusyLock:
        def __init__(self, _path) -> None:
            pass

        def acquire(self) -> bool:
            return False

    monkeypatch.setattr(app_module, "SingleInstance", BusyLock)


def test_the_close_button_hands_the_close_to_the_event_loop(second_instance) -> None:
    page = FakePage()

    app_module.main(page)

    assert page.dialogs, "لم يُعرض حوار النسخة الثانية"
    button = next(
        node for node in walk(page.dialogs[-1]) if isinstance(node, ft.FilledButton)
    )
    assert getattr(button, "content", "") == "إغلاق"

    button.on_click(None)

    assert inspect.iscoroutinefunction(page.window.close), (
        "الحقنة لم تعد coroutine، فالاختبار لا يقيس ما يزعم"
    )
    assert page.tasks == [page.window.close], (
        f"أمر الإغلاق لم يصل إلى الحلقة: {page.tasks}"
    )


def test_closing_without_a_loop_raises_nothing() -> None:
    """ضدّ المبالغة: صفحة بلا run_task (اختبار) لا تُسقط شيئاً."""

    class BarePage:
        def __init__(self) -> None:
            self.window = FakeWindow()

    app_module.close_window(BarePage())  # لا استثناء
