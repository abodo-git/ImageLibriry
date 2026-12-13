"""Enter وSpace على العنصر المركَّز يفعلان ما يفعله النقر، على العنصر نفسه.

المفتاح يمرّ من العنصر المركَّز إلى مستمع حول الشبكة وحول قائمة التصنيفات،
لا حول الجذر: مستمع حول الجذر يسلخ عن الصفحة ارتفاعها المحدود فيختفي الشريط
الجانبي (docs/measuring-ui.md).

وأهم حالة هي الجار: معالج مربوط بالعقدة الخطأ يفتح البطاقة المجاورة، فيبدو
التنقّل سليماً ويُفتح غير ما اختاره المستخدم. لذلك يُقاس العنصر المفتوح نفسه.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(40, 90, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 200), color).save(path)
    return path


def build(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    for day in (1, 2, 3, 4):
        make_image(tmp_path / "Data" / f"0{day}-Dec-2026" / f"2026-12-0{day}_022624.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.show_library()
    return app, library, page


def walk(control):
    yield control
    for attr in ("controls", "content", "actions"):
        value = getattr(control, attr, None)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, ft.Control):
                    yield from walk(item)
        elif isinstance(value, ft.Control):
            yield from walk(value)


def rel_path_of(card: ft.Control) -> str | None:
    """مسار الصورة التي تحملها البطاقة، من الزر نفسه لا من ترتيب الشبكة."""
    return getattr(card, "data", None)


def press(app, key: str = "Enter") -> None:
    app._on_key_down(SimpleNamespace(key=key))


def test_the_focused_card_key_opens_that_card_and_not_its_neighbour(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        cards = list(app.grid.controls)
        assert len(cards) >= 4, f"بطاقات في الشبكة: {len(cards)}"
        expected = rel_path_of(cards[2])
        assert expected is not None, "البطاقة الثالثة بلا صورة معروفة"

        cards[2].on_focus(None)
        press(app)

        assert app.current is not None, "Enter على بطاقة مركَّزة لم يفتح شيئاً"
        assert app.current.rel_path == expected
        assert app.current.rel_path != rel_path_of(cards[1])
        assert app.current.rel_path != rel_path_of(cards[3])
    finally:
        app.thumbs.stop()
        library.close()


def test_space_opens_the_card_too(tmp_path: Path, monkeypatch) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        cards = list(app.grid.controls)
        assert cards, "لا بطاقة في الشبكة"
        expected = rel_path_of(cards[1])
        cards[1].on_focus(None)
        press(app, " ")
        assert app.current is not None
        assert app.current.rel_path == expected
    finally:
        app.thumbs.stop()
        library.close()


def test_the_focused_category_key_selects_that_category(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page = build(tmp_path, monkeypatch)
    try:
        wanted = "02-Dec-2026"
        rows = [
            control
            for control in walk(app.sidebar_host)
            if isinstance(control, ft.TextButton)
            and any(
                isinstance(inner, ft.Text) and inner.value == wanted
                for inner in walk(control)
            )
        ]
        assert rows, "لم يُعثر على صفّ التصنيف"
        rows[0].on_focus(None)
        press(app)
        assert app.active_category == wanted
        shown = {
            rel_path_of(card)
            for card in app.grid.controls
            if rel_path_of(card) is not None
        }
        expected = {
            entry.rel_path
            for entry in library.entries.values()
            if entry.rel_path.startswith(wanted)
        }
        assert shown == expected
    finally:
        app.thumbs.stop()
        library.close()
