"""التحديث العادي يقول ما فعله: قرأ كم، وأضاف كم — كما تقول إعادة القراءة.

قيس قبل الإصلاح: «تم الفحص: لا صور جديدة» بلا كم قُرئ، و«تم التحديث: أضيفت N»
بلا الاثنين، وتحذيرٌ (ما اختفى أثناء الفحص) يستبدل الأعداد كلها فيُقرأ تحذير
بلا رقم.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, ScanReport


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with(tmp_path: Path, count: int = 3) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(1, count + 1):
        Image.new("RGB", (120, 90), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    return Library(root=tmp_path, scan_now=True)


def build(tmp_path: Path):
    library = library_with(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    return app, page, library


def test_the_plain_scan_says_how_many_were_read(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        app._on_refresh(None)
        said = page.dialogs[-1].content.value
        assert "قُرئت" in said, said
        assert "3 صور" in said, said
        assert "ولم يُضَف شيء" in said, said
    finally:
        library.close()


def test_the_line_adds_what_was_added_and_keeps_the_warning(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        Image.new("RGB", (120, 90), (200, 10, 10)).save(
            library.data_dir / "a" / "p4.jpg"
        )
        app._on_refresh(None)
        said = page.dialogs[-1].content.value
        assert "قُرئت" in said, said
        assert "أُضيفت صورة واحدة" in said, said

        # تحذير لا يستبدل الأعداد: يُضاف إلى السطر.
        page.dialogs.clear()
        report = ScanReport(checked=4, planned=4, added=1, trouble="اختفى ملف أثناء الفحص")
        app._finish_refresh(1, report)
        said = page.dialogs[-1].content.value
        assert "قُرئت 4 صور" in said, said
        assert "أُضيفت صورة واحدة" in said, said
        assert "اختفى ملف أثناء الفحص" in said, said
    finally:
        library.close()
