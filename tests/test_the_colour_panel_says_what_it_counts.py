"""قسم «أقرب الصور لوناً»: العنوان يقول ما عدّه، والانتظار ليس حكمًا.

قيس (19:32): `ui/colour_list.py` أقلّ ملف في `ui/` تغطيةً بالاسم في الفحوص
(1 من 5)، وهو المكان الوحيد الذي يبني هذا القسم للتفاصيل والالتقاط معًا. وهذه
حارسة تمرّ اليوم، لا عيبًا وجدته؛ تقيس ثلاث دعاوى تُقرأ على الشاشة:

1. العنوان يعدّ ما تحته: صفر ⇒ «لا صورة داخل 10» لا «(0)»، وواحدة ⇒ «صورة
   واحدة»، واثنتان ⇒ «صورتان».
2. ``pending`` ليست «لا شيء يشبهها»: البصمة لم تُحسب بعد، والنصّ يقول ذلك بدل
   أن يقرأ المستخدم غياب القائمة حكمًا على صورته.
3. الشريحة تحمل الرقم مرئيًّا لا في تلميح وحده، لأن 0.6 و9.4 ليسا الشيء نفسه.
"""

from __future__ import annotations

import flet as ft
import pytest

from ui.colour_list import (
    PENDING_NOTE,
    ColourItem,
    colour_chip,
    colour_panel,
    heading_text,
)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def test_the_heading_counts_what_it_shows() -> None:
    assert heading_text(0, 10) == "لا صورة داخل 10"
    assert "صورة واحدة" in heading_text(1, 10)
    assert "صورتان" in heading_text(2, 10)
    assert "(10 صور)" in heading_text(10, 10)


def texts_of(controls: list[ft.Control]) -> list[str]:
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attr in ("controls", "content"):
            value = getattr(node, attr, None)
            if isinstance(value, list):
                for inner in value:
                    walk(inner)
            elif value is not None and not isinstance(value, str):
                walk(value)

    for control in controls:
        walk(control)
    return found


def test_pending_is_not_an_empty_verdict() -> None:
    pending = colour_panel([], threshold=10, on_open=lambda _rel: None, pending=True)
    empty = colour_panel([], threshold=10, on_open=lambda _rel: None)

    pending_texts = texts_of(pending)
    empty_texts = texts_of(empty)
    assert PENDING_NOTE in pending_texts
    assert PENDING_NOTE not in empty_texts
    assert "لا صورة داخل 10" in empty_texts, empty_texts
    assert any(text == "أقرب الصور لوناً" for text in pending_texts), pending_texts


def test_the_chip_shows_the_number_not_only_a_tooltip() -> None:
    item = ColourItem("a/p.jpg", "p", "file:///x.jpg", 9.4)
    chip = colour_chip(item, lambda _rel: None)

    texts: list[str] = []

    def walk(node) -> None:
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            texts.append(node.value)
        for attr in ("controls", "content"):
            value = getattr(node, attr, None)
            if isinstance(value, list):
                for inner in value:
                    walk(inner)
            elif value is not None and not isinstance(value, str):
                walk(value)

    walk(chip)
    assert "9.4" in texts, texts
    assert chip.tooltip and "9.4" in chip.tooltip
