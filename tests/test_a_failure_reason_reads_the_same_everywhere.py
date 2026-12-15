"""السبب الواحد يُقرأ بالكلمة نفسها في المواضع الثلاثة التي تعرضه.

قيس (23:22 → 23:30): السبب المخزَّن نصّ النظام كما كتبه العامل، ويُعرض في ثلاثة
مواضع — شريط تحذير المصغرات، وتقرير إعادة بناء المصغرات، وقسم الألوان في
الإعدادات. اثنان منها كانا يترجمانه بـ`reason_text`، والثالث يعرضه بلفظه
(«أول سبب: cannot identify image file»). ولم يكن في أي موضع منهما خطأ يُرى
وحده: كل واحد كان مقروءاً، والفرق بينها هو العيب.

فالفحص يزرع سبباً واحداً في السجلين، ويقرأ المواضع الثلاثة، ويطلب في كل واحد
الكلمة العربية نفسها وألّا يظهر النصّ الخام. ومن يضيف موضعاً رابعاً يضيفه هنا.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

KNOWN = "cannot identify image file"
ARABIC = "الملف ليس صورة يمكن قراءتها"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def alert_text(alert) -> str:
    texts: list[str] = []
    stack = [alert]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            texts.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(texts)


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (200, 40, 40)).save(folder / "p1.jpg", quality=92)
    Image.new("RGB", (120, 90), (40, 200, 40)).save(folder / "p2.jpg", quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def test_the_three_places_say_the_same_word(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        library.record_thumb_failure("a/p2.jpg", KNOWN)
        library.record_colour_failure("a/p2.jpg", KNOWN)

        # 1) شريط تحذير المصغرات
        app._thumb_failures = library.thumb_failure_map()
        app._rebuild_alerts()
        strip = " ".join(alert_text(alert) for alert in app._alerts_area.controls)
        assert "تعذّر تجهيز المصغرات" in strip, strip

        # 2) تقرير إعادة بناء المصغرات
        app._integrity_controls = (ft.Text(), ft.TextButton(), ft.TextButton())
        app._rebuild_done(
            library.integrity_report(), "", 0, ["a/p2.jpg"], library.thumb_failure_map()
        )
        rebuilt = app._integrity_controls[0].value

        # 3) قسم الألوان
        colour = " ".join(
            line.value for line in app._colour_failure_lines() if isinstance(line, ft.Text)
        )

        for where, said in (
            ("شريط المصغرات", strip),
            ("إعادة بناء المصغرات", rebuilt),
            ("قسم الألوان", colour),
        ):
            assert ARABIC in said, f"{where} لا يقول السبب بالعربية: {said}"
            assert KNOWN not in said, f"{where} يعرض نصّ النظام: {said}"
    finally:
        library.close()


def tooltips(control, found: list[str] | None = None) -> list[str]:
    found = [] if found is None else found
    tip = getattr(control, "tooltip", None)
    if isinstance(tip, str) and tip:
        found.append(tip)
    for attr in ("content", "controls"):
        child = getattr(control, attr, None)
        if isinstance(child, list):
            for item in child:
                tooltips(item, found)
        elif child is not None and hasattr(child, "tooltip"):
            tooltips(child, found)
    return found


def test_the_strip_promises_a_tooltip_that_holds_the_detail(tmp_path: Path) -> None:
    """«السبب غير معروف، وتفاصيله في تلميح البطاقة» وعدٌ: التلميح يحمل النصّ.

    السبب الخام لا يُترجم حين لا يُعرف، ولا يُعرض على الشريط؛ مكانه تلميح
    البطاقة، وهو الموضع الرابع الذي يعرض السبب. فإن اختفى التلميح صار الشريط
    يُحيل إلى لا شيء.
    """
    app, library = build(tmp_path)
    try:
        raw = "Something happened in libjpeg"
        library.record_thumb_failure("a/p2.jpg", raw)
        app._thumb_failures = library.thumb_failure_map()
        app._rebuild_alerts()
        strip = " ".join(alert_text(alert) for alert in app._alerts_area.controls)
        assert "السبب غير معروف" in strip, strip
        assert "تلميح البطاقة" in strip, strip

        card = app._card(library.entries["a/p2.jpg"])
        assert raw in tooltips(card), tooltips(card)
    finally:
        library.close()
