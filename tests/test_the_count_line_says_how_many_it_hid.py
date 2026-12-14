"""سطر العدّ يقول كم أخفى «إخفاء المكرر» برقم، لا «هناك المزيد».

قيس قبل الإصلاح: أربع صور، اثنتان منها مكررتان، و«إخفاء المكرر» مفعّل —
السطر قال «المعروض في «الكل»: 3 صور · بدون المكرر»: يعرف القارئ أن تصفية
تعمل، ولا يعرف ماذا أخذت. والفرق بين ما طابق وما عُرض هو المحجوب في هذا
العرض بعينه، لا في المكتبة كلها.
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


def library_with_duplicates(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True, exist_ok=True)
    for index in (1, 2, 3, 4):
        Image.new("RGB", (120, 90), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.link_duplicates(["a/p1.jpg", "a/p2.jpg"])
    return library


def test_the_line_names_the_hidden_count_and_drops_it_when_nothing_is_hidden(
    tmp_path: Path,
) -> None:
    library = library_with_duplicates(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app.show_library()
        assert "بدون المكرر" not in app.count_text.value, app.count_text.value

        app.hide_duplicates = True
        app._refresh_list(update=False)
        assert app.count_text.value.endswith("· بدون المكرر: صورة واحدة"), (
            app.count_text.value
        )
        assert "3 صور" in app.count_text.value, app.count_text.value

        # وفي البحث: المحجوب يُعدّ في نتيجة البحث، لا في المكتبة كلها.
        app.query = "p3"
        app._refresh_list(update=False)
        said = app.count_text.value
        assert said.startswith("النتائج في «الكل»"), said
        assert "بدون المكرر" not in said, said  # لا شيء محجوب في هذه النتيجة
    finally:
        library.close()
