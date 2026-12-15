"""قاعدة: مقاس الشبكة والحد الافتراضي إعدادان في الإعدادات، والتغيير يُعلن ثمنه.

الشبكة كانت ثابتاً في الشيفرة، والحد الافتراضي كذلك، فكان تغييرهما يعني
تعديل سطر وبناء جديد. صارا إعدادين، والمقاس يُعرض مع تكلفته في الاسترجاع،
وتغيير الشبكة يطلب تأكيداً يقول عدد البصمات التي ستُمسح والزمن المقيس قبل أن
يمسح شيئاً.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def walk(control) -> list:
    found: list = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def said(control) -> str:
    """كل نص يراه المستخدم، ومنه عناوين الاختيار التي ليست ft.Text."""
    parts: list[str] = []
    for node in walk(control):
        if isinstance(node, ft.Text):
            parts.append(str(node.value))
        label = getattr(node, "label", None)
        if isinstance(label, str):
            parts.append(label)
    return " ".join(parts)


def library_with_two_photos(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    from PIL import Image

    for name, colour in (
        ("2026-01-01_090000.jpg", (200, 40, 40)),
        ("2026-01-02_090000.jpg", (40, 40, 200)),
    ):
        Image.new("RGB", (240, 180), colour).save(folder / name, quality=90)
    return Library(root=tmp_path, scan_now=True)


def signatures(library: Library) -> list[bytes | None]:
    return [
        library.colour_of(row["rel_path"])
        for row in library.conn.execute("SELECT rel_path FROM items")
    ]


def test_the_dialog_lists_every_size_with_its_retrieval_cost(tmp_path: Path) -> None:
    library = library_with_two_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.open_library_dialog()

    shown = said(page.dialogs[-1])
    for cost in ("99.1%", "90.6%", "82.9%"):
        assert cost in shown, f"المقاس بلا تكلفته في الاسترجاع: {cost}"
    assert "الموصى به" in shown
    assert "الحد الافتراضي" in shown


def test_changing_the_grid_states_the_count_and_the_time_before_it_clears(
    tmp_path: Path,
) -> None:
    library = library_with_two_photos(tmp_path)
    library.fill_missing_colours()
    assert all(signatures(library)), "التجهيزة بلا بصمات، فلا شيء يُقاس"
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    instance._choose_colour_grid(8)

    # لا شيء تغيّر بمجرد اختيار المقاس: التأكيد هو ما يمسح
    assert library.colour_grid() == 4
    assert all(signatures(library))
    dialog = page.dialogs[-1]
    assert "8×8" in said(dialog)
    assert "نصف مللي" in said(dialog), "لا يقول من أين جاء التقدير"
    assert "ثانية" in said(dialog)


def test_confirming_clears_once_and_recomputes_at_the_new_grid(tmp_path: Path) -> None:
    library = library_with_two_photos(tmp_path)
    library.fill_missing_colours()
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    instance._apply_colour_grid(8)

    assert library.colour_grid() == 8
    after = signatures(library)
    assert all(after), "لم يُعد الحساب بعد المسح"
    assert all(len(blob or b"") == 8 * 8 * 3 for blob in after), (
        "البصمة الجديدة ليست على الشبكة الجديدة"
    )


def test_the_default_threshold_is_a_setting_too(tmp_path: Path) -> None:
    library = library_with_two_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    instance._on_colour_threshold(SimpleNamespace(control=SimpleNamespace(value="6")))

    assert library.colour_threshold() == 6.0


def test_the_section_says_when_a_photo_could_not_be_read(tmp_path: Path) -> None:
    """صورة بلا بصمة لا تدخل المقارنة: تُقال هنا مع سببها، أو لا تُقال أبداً."""
    library = library_with_two_photos(tmp_path)
    library.fill_missing_colours()
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.open_library_dialog()
    assert "تعذّرت قراءة بصمتها" not in said(page.dialogs[-1])

    library.record_colour_failure("d/2026-01-01_090000.jpg", "OSError: boom")
    instance.open_library_dialog()
    shown = said(page.dialogs[-1])
    assert "تعذّرت قراءة بصمتها" in shown, "صورة مفقودة من المقارنة بلا كلمة"
    assert "صورة واحدة" in shown
    # السبب المخزَّن نصّ نظام: يُترجم إن عُرف، ويُقال إنه غير معروف إن لم يُعرف.
    # وكان الفحص يطلب ظهور "OSError" بلفظه، فكان يقيس نصّ نظام على شاشة عربية —
    # وهو ما تمنعه القاعدة في `docs/next-release.md` (قرار 77).
    assert "السبب غير معروف" in shown, "العدد بلا سبب لا يقول ما جرى"
