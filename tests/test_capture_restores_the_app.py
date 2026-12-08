"""قاعدة: خلفية النافذة تُعاد على كل طريق خروج من الالتقاط.

الجذر يرسم خلفيته، فتُفرَّغ أثناء الالتقاط ليرى المستخدم سطح مكتبه. مسار
واحد يعود بلا إعادة يترك نافذة شفافة أو فارغة، وهي أسوأ من العيب الأصلي
لأنها تبدو كبرنامج انكسر. هنا يُقاس كل مسار: نجاح، إلغاء، فشل فتح، وإغلاق
مكرر.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_broken_index import library_with_one_photo
from test_rotate_batch import FakePage

import main as app_module
import ui.library as library_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """بلا صفحة حقيقية: تحديث أي عنصر لا معنى له، ورميه يخفي المسار الحقيقي."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class FakeOverlay:
    """طبقة تسجّل ما يحدث لها بدل أن تلمس الشاشة."""

    def __init__(self, *args, **kwargs) -> None:
        self.on_close = None
        self.asked = 0
        self.start_error: Exception | None = None

    def start(self):
        self.asked += 1
        if self.start_error is not None:
            raise self.start_error
        return ft.Container(content=ft.Text("التقاط"))


@pytest.fixture()
def app(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(library_module, "CaptureOverlay", FakeOverlay)
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    instance = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    yield instance
    library.close()


def test_opening_the_overlay_clears_the_background(app) -> None:
    before = app.root.bgcolor
    app._on_capture(None)
    assert app.root.bgcolor == "#00000000"
    assert before != "#00000000"


def test_closing_puts_the_background_back(app) -> None:
    before = app.root.bgcolor
    app._on_capture(None)
    app._capture_overlay.on_close()
    assert app.root.bgcolor == before


def test_escape_and_right_click_take_the_same_restore_path(app) -> None:
    """الإلغاء ينادي stop، و stop ينادي on_close: مسار واحد للإعادة."""
    before = app.root.bgcolor
    app._on_capture(None)
    app._close_capture()
    assert app.root.bgcolor == before
    assert app._capture_overlay is None


def test_a_failed_open_leaves_the_app_as_it_was(app) -> None:
    before_bg = app.root.bgcolor
    before_content = app.root.content

    def explode(_self):
        raise RuntimeError("no screen")

    monkey = FakeOverlay()
    monkey.start = lambda: explode(monkey)
    # نزرع الطبقة الفاشلة عبر نفس المسار الذي يستخدمه الزر
    original = library_module.CaptureOverlay
    library_module.CaptureOverlay = lambda *args, **kwargs: monkey
    try:
        with pytest.raises(RuntimeError):
            app._on_capture(None)
    finally:
        library_module.CaptureOverlay = original
    assert app.root.bgcolor == before_bg
    assert app.root.content is before_content


def test_closing_twice_is_harmless(app) -> None:
    before = app.root.bgcolor
    app._on_capture(None)
    app._close_capture()
    app._close_capture()
    assert app.root.bgcolor == before
