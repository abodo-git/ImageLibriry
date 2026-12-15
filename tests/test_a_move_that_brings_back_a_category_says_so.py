"""قاعدة: نقل صورة لا يُعيد تصنيفاً حذفه المستخدم بلا كلمة.

قيس قبل الإصلاح (12:20): تصنيف «عمل» حُذف مجلده من خارج البرنامج، ثم نُقلت
صورة إليه: أُعيد إنشاء المجلد (``dir_recreated=True``) وقيل «نُقلت الصورة إلى
«عمل»» وحدها. وهو توأم قرار 50 في الاستعادة: الفعل نفسه في طريق آخر.
"""

from __future__ import annotations

import shutil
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


def build(tmp_path: Path):
    root = tmp_path / "lib"
    # لونان مختلفان: صورتان متطابقتان تُقرأان تكراراً، فيُرفض النقل («نفسها
    # موجودة في الهدف») ولا يقع ما يقيسه هذا الملف.
    for index, category in enumerate(("رحلات", "عمل")):
        path = root / "Data" / category / "2026-05-01_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 48), (10 + index * 90, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    entry = next(
        item for item in library.all_entries() if item.rel_path.startswith("رحلات/")
    )
    return app, page, library, root, entry


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_category_that_comes_back_is_said(tmp_path: Path) -> None:
    app, page, library, root, entry = build(tmp_path)
    try:
        shutil.rmtree(root / "Data" / "عمل")
        assert app._apply_move(entry, "عمل") is True

        line = said(page)
        assert "عمل" in line, line
        assert "أُعيد مجلد التصنيف" in line, line
        assert (root / "Data" / "عمل").is_dir()
    finally:
        library.close()


def test_a_normal_move_does_not_mention_a_folder(tmp_path: Path) -> None:
    """الضابط المقابل: التصنيف موجود فلا يُقال عن مجلد شيء."""
    app, page, library, root, entry = build(tmp_path)
    try:
        assert app._apply_move(entry, "عمل") is True

        line = said(page)
        assert "نُقلت الصورة إلى «عمل»" in line, line
        assert "أُعيد مجلد التصنيف" not in line, line
    finally:
        library.close()
