"""كل تصفية على سطر العدّ برقمها، لا اثنتان برقم وواحدة بلا.

قيس قبل الإصلاح: «· بدون المكرر: صورة واحدة · بلا مصغرة · تاريخ مخمَّن» —
ثلاثة توكنات على سطر واحد، اثنان بلا رقم. والرقم هو عدد المعروض نفسه حين تكون
التصفية مفعّلة: العرض **هو** تلك المجموعة، ورقم يخالف المعروض ادّعاء عن صور لا
تُرى.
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


def library_with(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True, exist_ok=True)
    # اسم بتاريخ: تاريخه من الاسم. وثالثة باسم بلا تاريخ: تاريخها مخمَّن.
    Image.new("RGB", (120, 90), (30, 20, 30)).save(folder / "2026-09-01_101010.jpg")
    Image.new("RGB", (120, 90), (60, 20, 30)).save(folder / "2026-09-02_101010.jpg")
    Image.new("RGB", (120, 90), (90, 20, 30)).save(folder / "بلا-تاريخ.jpg")
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    # صورة بلا مصغرة: تُحذف مصغرتها من الكاش، فيراها الفلتر.
    thumb = library.entries["a/2026-09-02_101010.jpg"].thumb_path
    thumb.unlink(missing_ok=True)
    library.entries["a/2026-09-02_101010.jpg"].thumb_path = None
    return library


def test_each_active_filter_says_how_many_photos_it_shows(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app.show_library()
        assert "بلا مصغرة" not in app.count_text.value

        app.no_thumb_only = True
        app._refresh_list(update=False)
        said = app.count_text.value
        assert "بلا مصغرة: صورة واحدة" in said, said

        app.no_thumb_only = False
        app.guessed_date_only = True
        app._refresh_list(update=False)
        said = app.count_text.value
        assert "تاريخ مخمَّن: صورة واحدة" in said, said
    finally:
        library.close()
