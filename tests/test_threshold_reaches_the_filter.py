"""قاعدة: الحدّ الذي يُغيَّر في الإعدادات يصل إلى الاقتراحات فعلاً.

الحدّ صار إعداداً محفوظاً، لكن نافذة التفاصيل كانت تحتفظ بنسختها منه بعد أول
لمسة على شريطها، فما يُغيَّر في الإعدادات بعدها لا يراه قسم الاقتراحات أبداً -
رقم محفوظ لا يُقرأ. القياس يمرّ من معالج الإعدادات نفسه، بعد أن يكون الحدّ قد
غُيِّر من نافذة التفاصيل مرة: تلك هي الحالة التي كانت تُفشل القاعدة.

ويُقاس الوجه الآخر أيضاً: تعديل الشريط في النافذة لا يكتب في الإعداد. من ينظر
في صورة لا يغيّر رقم كل الصور بلا أن يقول.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

BASE = (30, 90, 160)
CLOSE = (38, 95, 152)
FAR = (160, 60, 40)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_close_pair(tmp_path: Path) -> Library:
    data = tmp_path / "lib" / "Data" / "d"
    data.mkdir(parents=True)
    for name, colour in (
        ("2026-09-01_101010.jpg", BASE),
        ("2026-09-01_101011.jpg", CLOSE),
        ("2026-09-02_101010.jpg", FAR),
    ):
        Image.new("RGB", (320, 240), colour).save(data / name, quality=95)
    library = Library(root=tmp_path / "lib", scan_now=False)
    library.scan()
    # المصغرات تُصنع هنا لا في عامل الخلفية: البصمة تُقرأ من المصغرة، فلو
    # تركنا العامل لصار القسم «لم تُحسب بعد» حسب توقيت الجهاز.
    while library.fill_missing_thumbs(50):
        pass
    return library


def open_app(library: Library):
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return app, page


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attribute in ("content", "controls"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def said(control) -> str:
    """كل نص يراه المستخدم، ومنه عناوين الاختيار التي ليست ft.Text."""
    parts = list(texts(control))
    stack = [control]
    while stack:
        node = stack.pop()
        label = getattr(node, "label", None)
        if isinstance(label, str):
            parts.append(label)
        for attribute in ("content", "controls", "actions", "title"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(parts)


def entry_of(library: Library, rel_path: str):
    return next(item for item in library.all_entries() if item.rel_path == rel_path)


def neighbour_distance(library: Library, entry) -> float:
    found = library.similar_by_colour(entry.rel_path, threshold=200.0)
    assert found, "التجهيزة بلا جار قريب، فلا شيء يُقاس"
    return found[0][1]


def test_a_threshold_changed_in_settings_beats_one_set_in_the_window(tmp_path: Path) -> None:
    library = library_with_close_pair(tmp_path)
    app, _page = open_app(library)
    try:
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        distance = neighbour_distance(library, entry)
        assert 4.0 < distance < 10.0, (
            f"المسافة {distance:.2f} ليست بين الأرقام التي يقيسها الاختبار"
        )

        # الحالة الافتراضية: الجار داخل الحد
        app.show_detail(entry)
        assert any("أقرب الصور لوناً" in line for line in texts(app.root.content))

        # ثم من شريط النافذة: تعديل مؤقت يستبعد الجار
        app._set_colour_threshold(SimpleNamespace(control=SimpleNamespace(value=6.0)))
        shown = texts(app.root.content)
        assert any("لا صورة داخل 6" in line for line in shown), shown

        # ثم من الإعدادات: الأحدث يصل، والتعديل المؤقت لا يحجبه
        app._on_colour_threshold(SimpleNamespace(control=SimpleNamespace(value="20")))
        assert library.colour_threshold() == 20.0
        app.show_detail(entry)
        assert any("أقرب الصور لوناً" in line for line in texts(app.root.content))

        # وتغيير آخر يستبعد الجار، فيُقرأ الرقم الجديد في العنوان
        app._on_colour_threshold(SimpleNamespace(control=SimpleNamespace(value="4")))
        app.show_detail(entry)
        shown = texts(app.root.content)
        assert any("لا صورة داخل 4" in line for line in shown), shown
    finally:
        app.thumbs.stop()
        library.close()


def test_the_window_slider_does_not_write_the_stored_default(tmp_path: Path) -> None:
    library = library_with_close_pair(tmp_path)
    app, _page = open_app(library)
    try:
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        app.show_detail(entry)
        app._set_colour_threshold(SimpleNamespace(control=SimpleNamespace(value=6.0)))

        assert library.colour_threshold() == 10.0, "تعديل النافذة كتب في رقم كل الصور"
    finally:
        app.thumbs.stop()
        library.close()


def test_the_settings_row_shows_the_number_the_strip_starts_from(tmp_path: Path) -> None:
    library = library_with_close_pair(tmp_path)
    app, page = open_app(library)
    try:
        app._on_colour_threshold(SimpleNamespace(control=SimpleNamespace(value="6")))
        app.open_library_dialog()
        assert "الحد الافتراضي: 6" in said(page.dialogs[-1])
        assert library.colour_threshold() == 6.0
    finally:
        app.thumbs.stop()
        library.close()


def test_the_setting_says_what_the_number_measures(tmp_path: Path) -> None:
    library = library_with_close_pair(tmp_path)
    app, page = open_app(library)
    try:
        app.open_library_dialog()
        shown = said(page.dialogs[-1])
        assert "مسافة لونية" in shown, shown
        # المقياس نفسه المكتوب تحت كل صورة مقترحة، لا مقياس ثانٍ يُخترع هنا
        assert "تحت كل صورة" in shown, shown
        assert "الصفر لون مطابق" in shown, shown
    finally:
        app.thumbs.stop()
        library.close()
