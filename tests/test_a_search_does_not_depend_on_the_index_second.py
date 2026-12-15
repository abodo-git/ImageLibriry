"""السؤال الواحد لا يعطي جوابين بحسب ثانية من الإقلاع.

قيس (00:51) في مكتبة 2000 صورة: قبل بناء فهرس البحث «src» → **0** و«c10» → **0**،
وبعده «src» → **2000** و«c10» → **100**. السبب أن الفرع الاحتياطي كان يسأل عمود
المسار فقط إذا «بدا الاستعلام مساراً» (شرطة أو نقطة)، والفهرس يسأله دائماً.
فمن يبحث عن اسم مجلد قبل جهوز الفهرس يحصل على «لا توجد نتائج» عن مجلد فيه مئات
الصور — صفرٌ واثق عن شيء موجود.

الآن: المسار يُسأل دائماً ببداية مقطع (`instr('/'||rel_path, '/'||word)`)، فلا
يطابق «1» صوراً لم يكتب أحد مسارها، ويطابق «سفر» و«c10» صورهما. وحين يكون
الفهرس غير جاهز يُقال ذلك في سطر العدّ وفي حالة الفراغ، فلا يبدو الفرق عيباً في
بحثه.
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


def build(tmp_path: Path) -> Library:
    for folder_name in ("سفر", "c10"):
        folder = tmp_path / "Data" / folder_name
        folder.mkdir(parents=True)
        for index in range(3):
            Image.new("RGB", (60, 40), (10 + index * 40, 20, 30)).save(
                folder / f"p{index}.jpg"
            )
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    return library


def test_a_folder_name_finds_its_photos_before_the_index(tmp_path: Path) -> None:
    library = build(tmp_path)
    try:
        assert library.search_index_pending() is True
        for word in ("سفر", "c10"):
            found = [entry.rel_path for entry in library.search(word)]
            assert len(found) == 3, (word, found)
            assert all(word in path for path in found), (word, found)
    finally:
        library.close()


def test_a_bare_number_does_not_match_every_path(tmp_path: Path) -> None:
    """الشرط الجديد يطابق بداية مقطع، لا كل جزء من نصّ: «1» لا تجد «p1000»."""
    folder = tmp_path / "Data" / "d1"
    folder.mkdir(parents=True)
    Image.new("RGB", (60, 40), (30, 60, 90)).save(folder / "p.jpg")
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        # «1» ليست بداية مقطع في `d1/p.jpg`، ولا في الاسم: لا نتيجة.
        assert library.search("1") == []
        # و«d1» بداية مقطع: تجدها.
        assert [entry.rel_path for entry in library.search("d1")] == ["d1/p.jpg"]
    finally:
        library.close()


def test_the_count_line_says_the_search_is_by_name_until_the_index(tmp_path: Path) -> None:
    library = build(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app.query = "سفر"
        app._total = len(library.search("سفر"))
        said = app._count_line()
        assert "حتى يجهز فهرس البحث" in said, said

        # وبعد جهوز الفهرس لا يُقال: البحث صار في الفهرس.
        library.ensure_search_index()
        assert library.search_index_pending() is False
        assert "حتى يجهز فهرس البحث" not in app._count_line()
    finally:
        library.close()


def test_the_empty_state_says_it_too(tmp_path: Path) -> None:
    library = build(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app.query = "كلمة ليست في المكتبة"
        app.active_category = None
        empty = app._empty_state()
        texts: list[str] = []
        stack = [empty]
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
        said = " ".join(texts)
        assert "لا توجد نتائج مطابقة" in said, said
        assert "حتى يجهز فهرس البحث" in said, said
    finally:
        library.close()
