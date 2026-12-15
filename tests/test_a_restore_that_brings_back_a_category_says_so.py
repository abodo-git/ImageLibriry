"""قاعدة: استعادة صورة لا تُعيد تصنيفاً حذفه المستخدم بلا كلمة.

قيس قبل الإصلاح (11:54): صورة في تصنيف «رحلات» نُقلت إلى السلة، ثم حُذف مجلد
التصنيف من خارج البرنامج، ثم استُعيدت الصورة: أُعيد إنشاء المجلد
(``category_dir_back=True``) وقيل «تمت استعادة الصورة» وحدها. فمن حذف تصنيفاً
يجده عاد في الشريط الجانبي بلا تفسير.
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


def build(tmp_path: Path, category: str):
    root = tmp_path / "lib"
    path = root / "Data" / category / "2026-05-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), (10, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    library.trash(library.all_entries()[0])
    return app, page, library, root


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_a_category_that_comes_back_is_said(tmp_path: Path) -> None:
    app, page, library, root = build(tmp_path, "رحلات")
    try:
        shutil.rmtree(root / "Data" / "رحلات")
        assert app._apply_restore(library.trashed_entries()[0]) is True

        line = said(page)
        assert "رحلات" in line, line
        assert "أُعيد مجلد التصنيف" in line, line
        assert (root / "Data" / "رحلات").is_dir()
    finally:
        library.close()


def test_a_normal_restore_does_not_mention_a_folder(tmp_path: Path) -> None:
    """الضابط المقابل: تصنيفه موجود فلا يُقال عن مجلد شيء."""
    app, page, library, root = build(tmp_path, "رحلات")
    try:
        assert app._apply_restore(library.trashed_entries()[0]) is True

        line = said(page)
        assert "تمت استعادة" in line, line
        assert "أُعيد مجلد التصنيف" not in line, line
    finally:
        library.close()
