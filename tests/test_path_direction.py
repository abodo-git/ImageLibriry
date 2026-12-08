"""قاعدة: المسار المعروض في واجهة عربية يُرسم بالترتيب الذي على القرص.

قيس في نافذة حقيقية (xvfb + scrot): المسار
``/tmp/Data/عربي/2026-09-04_101010.jpg`` داخل فقرة عربية كان يُرسم
``/tmp/Data/101010_04-09-2026/عربي.jpg`` - المجلد العربي واسم الملف تبادلا
الموضع، لأن اسم الملف يبدأ بأرقام يقرأها المحرّك رقماً عربياً بعد حرف عربي.
علامتا العزل (LRI…PDI) وحدهما لم تكفيا؛ والعلامة LRM بعد كل فاصل تجعل كل
مقطع يبدأ من اليسار فيبقى الترتيب.

هذا الاختبار يحرس الشرط الذي يجعل ذلك ممكناً، لا شكل النص: كل فاصل يتبعه
LRM، وإزالة العلامات تعيد المسار الأصلي حرفاً بحرف.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_broken_index import make_image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, isolate_ltr

LRM = "\u200e"
LRI, PDI = "\u2066", "\u2069"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def nodes(control) -> list:
    found: list = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_every_separator_is_followed_by_a_left_to_right_mark() -> None:
    path = "/tmp/Data/عربي/2026-09-04_101010.jpg"
    marked = isolate_ltr(path)
    assert marked.startswith(LRI) and marked.endswith(PDI)
    body = marked[len(LRI) : -len(PDI)]
    for index, char in enumerate(body):
        if char in "/\\":
            assert body[index + 1] == LRM, f"فاصل بلا علامة اتجاه: {body!r}"
    # العلامات لا تغيّر المسار نفسه
    assert body.replace(LRM, "") == path


def test_the_alert_shows_the_path_the_way_it_is_on_disk(tmp_path: Path) -> None:
    data = tmp_path / "Data" / "طبيعة"
    data.mkdir(parents=True)
    make_image(data / "2026-09-04_101010.jpg")
    library = Library(root=tmp_path, scan_now=True)
    library.record_thumb_failure(
        "طبيعة/2026-09-04_101010.jpg", "cannot identify image file"
    )
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    shown = [
        node
        for node in nodes(instance.root.content)
        if isinstance(node, ft.Text) and "2026-09-04_101010" in str(node.value)
    ]
    assert shown, "التحذير لا يعرض المسار، فلا شيء يُقرأ"
    for node in shown:
        text = str(node.value)
        assert text.startswith(LRI) and text.endswith(PDI)
        body = text[len(LRI) : -len(PDI)]
        # الاختصار من الوسط يحفظ الجذر واسم الملف، فيبقى الاسم مقروءاً
        assert body.replace(LRM, "").endswith("2026-09-04_101010.jpg"), (
            f"المعروض ليس المسار على القرص: {body!r}"
        )
        for index, char in enumerate(body):
            if char in "/\\":
                assert body[index + 1] == LRM, "اسم يبدأ بأرقام بعد مجلد عربي سينزلق"
