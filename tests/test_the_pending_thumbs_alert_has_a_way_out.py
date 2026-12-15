"""«بلا مصغرة: N، والتجهيز متوقف» كان التحذير الوحيد في الشريط بلا زر.

بقية التحذيرات لها زر يفعل ما تقوله (تحديث الآن، إعادة المحاولة، إخفاء،
عرضها). هذا وحده كان يقول الطريق بكلمات: «أعد بناءها من الإعدادات ← سلامة
المكتبة». وصاحبه واقف على الشاشة التي كشفت النقص، فيُطلب منه أن يتركها ويبحث
في الإعدادات عن زر يفعل الشيء نفسه. والزر هنا يفعل ما يقوله.

ويُقاس الشيء لا الشكل: بعد الضغط تُبنى المصغرة فعلاً، ويختفي التحذير.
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


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (240, 180), (40, 90, 160)).save(folder / "p.jpg", quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    # صورة بلا مصغرة: تُسقط المصغرة من الصف ومن القرص بعد الإقلاع، فلا يبنيها
    # عامل خلفي بين السطر والذي يليه.
    for thumb in library.thumbs_dir.rglob("*"):
        if thumb.is_file():
            thumb.unlink()
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL, fit = NULL")
    library.conn.commit()
    return app, library


def find_alert(app, start: str):
    for alert in app._alerts_area.controls:
        texts: list[ft.Text] = []
        buttons: list[ft.TextButton] = []
        stack = [alert]
        while stack:
            node = stack.pop()
            if isinstance(node, ft.Text):
                texts.append(node)
            if isinstance(node, ft.TextButton):
                buttons.append(node)
            for attr in ("content", "controls"):
                child = getattr(node, attr, None)
                if isinstance(child, list):
                    stack.extend(child)
                elif child is not None:
                    stack.append(child)
        said = " ".join(text.value for text in texts if text.value)
        if said.startswith(start):
            return said, buttons
    raise AssertionError(f"لا تحذير يبدأ بـ«{start}»")


def test_the_stopped_thumb_alert_rebuilds_from_where_it_is(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        app._refresh_alerts()
        said, buttons = find_alert(app, "بلا مصغرة")
        assert "التجهيز متوقف" in said, said
        assert len(buttons) == 1, [getattr(b, "content", None) for b in buttons]
        button = buttons[0]
        assert getattr(button, "content", "") == "أعد صناعة المصغرات", getattr(
            button, "content", None
        )

        button.on_click(None)

        assert library.paths_without_thumbnail() == [], "لم تُبنَ المصغرة بالزر"
        said_after = " ".join(
            text.value
            for alert in app._alerts_area.controls
            for text in [alert]
            if isinstance(text, ft.Text)
        )
        assert "بلا مصغرة" not in said_after, "بقي التحذير بعد أن زال سببه"
    finally:
        library.close()


def test_the_running_alert_promises_nothing_it_cannot_do(
    tmp_path: Path, monkeypatch
) -> None:
    """«جاري» ليست حالة تحتاج زراً: لا يُعرض زر لشيء يعمل الآن."""
    app, library = build(tmp_path)
    try:
        # العامل الحقيقي لا يعمل هنا، و«جاري» تُقاس من الخيط الحيّ، فتُحقن
        # الحالة بدل انتظار خيط: الحقنة تُقاس بأنها وقعت (الشعار ظهر).
        monkeypatch.setattr(
            type(app.thumbs), "running", property(lambda self: True)
        )
        app._refresh_alerts()
        said, buttons = find_alert(app, "جاري تجهيز المصغرات")
        assert "بلا مصغرة" not in said
        assert buttons == [], [getattr(b, "content", None) for b in buttons]
    finally:
        library.close()
