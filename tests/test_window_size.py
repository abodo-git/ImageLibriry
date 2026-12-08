"""مقاس النافذة: يُقرأ من الإعدادات ويُحفظ عند الإغلاق.

كان ثابتاً في الشيفرة، فالنافذة تفتح دائماً 1200x850 ولا تتذكّر ما كبّرها به
المستخدم. الاختبار يثبت أن المقاس المحفوظ يُقرأ، وأن التالف يعود إلى
الافتراضي بدل نافذة بحجم صفر.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import core
from ui.base import ScreenBase


def test_absent_size_falls_back_to_the_default(tmp_path: Path) -> None:
    assert core.window_size(path=tmp_path / "settings.json") == core.WINDOW_DEFAULT


def test_a_saved_size_is_honoured(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    core.save_window_size(1500, 1030, path=settings)
    assert core.window_size(path=settings) == (1500, 1030)


@pytest.mark.parametrize("junk", [[0, 0], [10, 10], ["a", "b"], [1], "big", None, {}])
def test_junk_falls_back_to_the_default(tmp_path: Path, junk: object) -> None:
    settings = tmp_path / "settings.json"
    core.save_setting("window_size", junk, path=settings)
    assert core.window_size(path=settings) == core.WINDOW_DEFAULT


def test_closing_the_window_saves_the_size(tmp_path: Path, monkeypatch) -> None:
    """الإغلاق يكتب المقاس: ما لا يُحفظ عند الإغلاق لا يوجد عند الفتح التالي."""
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)

    class Window:
        width, height = 1500, 1030
        min_width = min_height = 0
        on_event = None

    class Page:
        window = Window()
        title = ""
        rtl = False
        padding = 0
        bgcolor = None
        theme_mode = None

    class Event:
        type = __import__("flet").WindowEventType.CLOSE

    import flet as ft

    app = object.__new__(ScreenBase)
    app.page = Page()
    app._configure_page()
    assert (Page.window.width, Page.window.height) == core.WINDOW_DEFAULT

    Page.window.width, Page.window.height = 1500, 1030
    app._on_window_event(Event())
    assert core.window_size(path=settings) == (1500, 1030)
    assert ft is not None
