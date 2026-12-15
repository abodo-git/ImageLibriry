"""قاعدة: خبر الفحص في الإقلاع بالجملة نفسها التي تقولها الشاشة والإعدادات.

قيس قبل الإصلاح (05:33): الفحص في الخلف عند الإقلاع كان يقول «تم التحديث:
أضيفت صورة واحدة» — وهي الصيغة نفسها التي أُزيلت من شاشة الإعدادات في وحدة
سابقة، ونجت هنا لأن حارس «شكل واحد لتقرير الفحص» كان يقرأ ``ui/`` وحدها.

والمقيس: الجملة المشتركة تُقال (قُرئت كم، وأُضيفت كم)، والصيغة القديمة لا
تظهر، وحالة «لم تُفحص المكتبة كلها» تُقال مع العدد لا بدله.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def make_app(tmp_path: Path):
    root = tmp_path / "lib"
    (root / "Data" / "d").mkdir(parents=True)
    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, page, library, root


def said(page) -> list[str]:
    return [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]


def test_the_startup_scan_uses_the_one_sentence(tmp_path: Path) -> None:
    app, page, library, root = make_app(tmp_path)
    try:
        Image.new("RGB", (80, 60), (10, 20, 30)).save(root / "Data" / "d" / "p1.jpg")
        app._background_scan()

        texts = said(page)
        scan_lines = [text for text in texts if "تم الفحص" in text or "تم التحديث" in text]
        assert scan_lines, texts
        line = scan_lines[-1]
        assert "تم الفحص: قُرئت" in line, line
        assert "أُضيفت صورة واحدة" in line, line
        assert not any("تم التحديث" in text for text in texts), texts
    finally:
        app.thumbs.stop()
        library.close()


def test_a_partial_scan_says_so_with_the_number(tmp_path: Path) -> None:
    app, page, library, root = make_app(tmp_path)
    try:
        Image.new("RGB", (80, 60), (10, 20, 30)).save(root / "Data" / "d" / "p1.jpg")
        Image.new("RGB", (80, 60), (90, 20, 30)).save(root / "Data" / "d" / "p2.jpg")
        library.scan()
        report = library.last_scan
        # مجلد تعذّرت قراءته: الفحص لم يرَ المكتبة كلها، والعدد ناقص.
        report.unreadable_dirs = ["d/محجوب"]
        assert report.partial is True

        app._refresh_after_background(2, report)

        line = said(page)[-1]
        assert "تم الفحص: قُرئت" in line, line
        assert "لم تُفحص المكتبة كلها" in line, line
        assert "تم التحديث" not in line, line
    finally:
        app.thumbs.stop()
        library.close()
