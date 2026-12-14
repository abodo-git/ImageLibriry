"""قاعدة: الشبكة لا تُلقي موضع المستخدم إلا إذا تغيّر ما يُعرض.

قيست العلّة قبل الإصلاح على مكتبة 100,000 صورة: بعد تحميل 840 بطاقة وفتح
الصورة رقم 400، ضغط «رجوع» أعاد 120 بطاقة فقط، والشبكة إلى أعلاها. أي أن كل
صورة يفتحها من عمق المجلد تكلّفه ستّ صفحات وتمريراً من جديد.

الآن العودة تعيد بناء الشبكة من موضعها في استعلام واحد (840 بطاقة = 119ms
بناء، و15ms استعلام)، وتغيير البحث أو المجلد أو «إخفاء المكرر» يبدأ من الأول
لأنه عرض آخر لا موضع آخر.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image

import main as app_module
import ui.library as library_module
from core import Library


def make_image(path: Path, color=(30, 60, 90), size=(160, 120)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


class FakePage:
    """أقل صفحة تكفي: حوارات متتبَّعة، وخيط يُنفَّذ في مكانه."""

    def __init__(self) -> None:
        self.title = ""
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = SimpleNamespace(
            width=1200, height=850, min_width=920, min_height=640
        )
        self.services = SimpleNamespace()
        self.dialogs: list[ft.Control] = []
        self.added = None

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None

    def run_thread(self, handler, *args, **kwargs):
        handler(*args, **kwargs)


def card_captions(control) -> list[str]:
    """يجمع نصوص البطاقات المعروضة في الشبكة."""
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    # صفحات صغيرة: القاعدة تُقاس بالعدد لا بحجم الصفحة
    monkeypatch.setattr(library_module, "PAGE_SIZE", 4)


@pytest.fixture
def app(tmp_path: Path):
    for index in range(10):
        make_image(tmp_path / "Data" / "d" / f"2026-11-{index + 1:02d}_090000.jpg")
    library = Library(root=tmp_path, scan_now=True)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.show_library()
    yield instance, page, library
    instance.thumbs.stop()
    library.close()


def test_the_first_screen_is_one_page(app) -> None:
    instance, _page, library = app
    assert instance._loaded == 4
    assert len(instance.grid.controls) == 4


def test_back_from_a_photo_keeps_the_pages_that_were_loaded(app) -> None:
    instance, _page, library = app
    instance._append_page(update=False)
    assert instance._loaded == 8

    target = library.all_entries()[5]
    instance.show_detail(target)
    assert instance.current is target

    instance.show_library()

    assert instance._loaded == 8
    assert len(instance.grid.controls) == 8
    # البطاقة التي فُتحت ما زالت في الشبكة
    shown = " ".join(card_captions(instance.grid))
    assert target.date.strftime("%Y-%m-%d") in shown


def test_back_restores_the_pages_in_one_query(app, monkeypatch) -> None:
    instance, _page, library = app
    instance._append_page(update=False)
    instance.show_detail(library.all_entries()[6])

    calls: list[int] = []
    real = library.page_with_total

    def spy(start, limit, *args, **kwargs):
        calls.append(limit)
        return real(start, limit, *args, **kwargs)

    monkeypatch.setattr(library, "page_with_total", spy)
    instance.show_library()

    assert calls == [8], calls


def test_back_restores_the_scroll_offset(app, monkeypatch) -> None:
    instance, _page, library = app
    instance._append_page(update=False)
    instance._on_grid_scroll(SimpleNamespace(pixels=1234, max_scroll_extent=9000))

    offsets: list[float] = []
    # الأمر يُسلَّم إلى حلقة الأحداث لا يُنادى مباشرة: `scroll_to` غير متزامنة،
    # ونداؤها بلا انتظار كان يبني كائناً ويُسقطه فلا يتحرك شيء (قيس 21:22).
    monkeypatch.setattr(
        _page,
        "run_task",
        lambda handler, **kwargs: offsets.append(kwargs.get("offset")),
        raising=False,
    )
    instance.show_detail(library.all_entries()[3])
    instance.show_library()

    assert offsets == [1234]


def test_the_place_we_return_to_is_the_position_the_screen_reported(
    app, monkeypatch
) -> None:
    """الموضع المُعاد هو ما أبلغ عنه العميل أنه رسمه، ويبقى عبر رحلتين.

    لا يُعاد حسابه من الشبكة الجديدة، ولا يُصفَّر بإعادة البناء: صورة يفتحها
    ثم يرجع ثم يفتح أخرى ثم يرجع تجد الموضع نفسه.
    """
    instance, _page, library = app
    instance._append_page(update=False)
    instance._on_grid_scroll(SimpleNamespace(pixels=1234, max_scroll_extent=9000))

    offsets: list[float] = []
    monkeypatch.setattr(
        _page,
        "run_task",
        lambda handler, **kwargs: offsets.append(kwargs.get("offset")),
        raising=False,
    )

    instance.show_detail(library.all_entries()[3])
    instance.show_library()
    instance.show_detail(library.all_entries()[7])
    instance.show_library()

    assert offsets == [1234, 1234]


def test_a_view_change_starts_from_the_first_page(app) -> None:
    instance, _page, library = app

    def position_after(change) -> int:
        instance._append_page(update=False)
        assert instance._loaded == 8
        change()
        return instance._loaded

    assert position_after(lambda: instance._clear_search()) == 4
    assert position_after(lambda: instance._apply_search()) == 4
    assert position_after(lambda: instance._reveal_selection()) == 4
    assert position_after(lambda: instance._select_category(None)) == 4
    assert (
        position_after(
            lambda: instance._on_toggle_duplicates(
                SimpleNamespace(control=SimpleNamespace(value=True))
            )
        )
        == 4
    )


def test_a_view_change_forgets_the_scroll_offset(app, monkeypatch) -> None:
    instance, _page, library = app
    instance._on_grid_scroll(SimpleNamespace(pixels=900, max_scroll_extent=9000))
    instance._clear_search()
    assert getattr(instance, "_scroll_offset", 0.0) == 0.0

    offsets: list[float] = []
    monkeypatch.setattr(
        ft.GridView, "scroll_to", lambda self, offset=None, **kw: offsets.append(offset)
    )
    instance.show_library()
    assert offsets == []


def test_back_after_deleting_the_photo_lands_where_you_were(app) -> None:
    instance, _page, library = app
    instance._append_page(update=False)
    target = library.all_entries()[5]

    instance.show_detail(target)
    library.trash(target)
    instance.show_library()

    assert instance._loaded == 8
    shown = " ".join(card_captions(instance.grid))
    assert target.date.strftime("%Y-%m-%d") not in shown
    assert library.count("ok") == 9


def test_a_batch_action_keeps_the_place_in_the_list(app) -> None:
    instance, _page, library = app
    instance._append_page(update=False)
    entries = library.all_entries()[:2]
    instance.select_mode = True
    instance.selected = {entry.rel_path: entry for entry in entries}

    instance._batch_rotate(None)

    assert instance._loaded == 8
    assert [entry.rotate for entry in entries] == [1, 1]
