"""العودة من التفاصيل تُعيد الشبكة إلى موضعها، لا إلى أولها.

`scroll_to` في هذه النسخة من Flet دالة غير متزامنة (coroutine). وكانت تُنادى
بلا انتظار، فيُبنى الكائن ويُسقط: لا يتحرك شيء، ويرفع المترجم تحذيراً —
«coroutine 'ScrollableControl.scroll_to' was never awaited». فمن فتح الصورة رقم
400 وضغط «رجوع» وجد نفسه عند أول الشبكة، وكل ما حُمّل قبلها ضاع.

والاختبار يقيس أن الأمر يُسلَّم إلى من يملك الحلقة، وبالموضع المحفوظ نفسه.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class TaskPage(FakePage):
    """صفحة تسجّل ما يُسلَّم إلى run_task، كما تفعل الصفحة الحقيقية."""

    def __init__(self) -> None:
        super().__init__()
        self.tasks: list[tuple[object, dict]] = []

    def run_task(self, handler, *args, **kwargs):
        self.tasks.append((handler, kwargs))


def build(tmp_path: Path, count: int = 3):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for index in range(count):
        Image.new("RGB", (80, 60), (index * 40 % 255, 90, 160)).save(folder / f"p{index:03d}.jpg")
    library = Library(root=tmp_path)
    page = TaskPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library, page


def test_the_saved_offset_is_handed_to_the_event_loop(tmp_path: Path) -> None:
    app, library, page = build(tmp_path)
    try:
        app.show_library(restore=False)
        entry = next(iter(library.all_entries()))
        app.show_detail(entry)
        app._scroll_offset = 4800.0
        page.tasks.clear()

        app.show_library(restore=True)

        assert page.tasks, "لم يُسلَّم أمر التمرير إلى الحلقة، فلا عودة للموضع"
        handler, kwargs = page.tasks[-1]
        assert handler == app.grid.scroll_to, handler
        assert kwargs.get("offset") == 4800.0, kwargs
    finally:
        library.close()


def test_no_offset_means_no_scroll_command(tmp_path: Path) -> None:
    """ضدّ المبالغة: مكتبة تُفتح من أولها لا تُطلب منها تمريرة إلى الصفر."""
    app, library, page = build(tmp_path)
    try:
        app.show_library(restore=False)
        entry = next(iter(library.all_entries()))
        app.show_detail(entry)
        app._scroll_offset = 0.0
        page.tasks.clear()

        app.show_library(restore=True)

        assert page.tasks == [], page.tasks
    finally:
        library.close()


def test_paging_reaches_the_last_photo_without_repeating_or_dropping(
    tmp_path: Path,
) -> None:
    """الأسئلة الثلاثة على الشبكة: لا تكرار، ولا نقص، وآخر صورة تُبلَغ.

    مكتبة لا تُبلغ آخرها تُقرأ كأنها ناقصة. و270 صورة (صفحتان كاملتان ونصف)
    تقيس الحالتين معاً: صفحة كاملة، وباقي الصفحة الأخيرة.
    """
    app, library, page = build(tmp_path, count=270)
    try:
        app.show_library(restore=False)
        first_page = len(app.grid.controls)
        assert first_page == 120, first_page

        rounds = 0
        while app._loaded < app._total and rounds < 20:
            app._append_page(update=False)
            rounds += 1

        assert app._loaded == app._total == 270, (app._loaded, app._total)
        assert len(app.grid.controls) == 270, len(app.grid.controls)
        keys = list(app._card_slots)
        assert len(keys) == len(set(keys)) == 270, (len(keys), len(set(keys)))
        assert set(keys) == set(library.paths_in_view(None, "", []))
    finally:
        library.close()
