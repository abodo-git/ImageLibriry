"""قاعدة: صورة ذهب ملفها لا تُسقط إعادة تسمية التصنيف، وصفّها ينتقل ويُقال.

قيس قبل الإصلاح (05:12): تصنيف فيه ثلاث صور إحداها ملفها غائب كان **لا يُعاد
تسميته أبداً**: «تعذّرت إعادة تسمية صورة واحدة من 3 صور، أوّلها «p3.jpg»:
اختفى ملف الصورة «p3.jpg» فلم تُنقل. أعد المحاولة لتكمل الباقي» — ودعوة
«أعد المحاولة» كانت وعداً لا يمكن الوفاء به: الملف لن يعود، وكل محاولة تصطدم
بالشيء نفسه. وتصنيفٌ فيه صورة غائبة كان يبقى باسمين في الشريط.

والآن: الصفّ ينتقل مع التصنيف (الفهرس بيانات لا قرص)، وملف الصورة لا يُنقل
لأنه ليس هناك، وحالة الصفّ تُقال كما قيست (missing لا ok)، والسطر يقول أيّ
صورة كانت.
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


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    for index in (1, 2, 3):
        Image.new("RGB", (80, 60), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    return Library(root=root, scan_now=True)


def rows(library: Library) -> list[tuple[str, str]]:
    return [
        (row["rel_path"], row["status"])
        for row in library.conn.execute("SELECT rel_path, status FROM items ORDER BY rel_path")
    ]


def said(page) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def test_the_rename_completes_and_the_row_moves(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        victim = library.all_entries()[0]
        victim.path.unlink()

        moved = library.rename_category("a", "b")

        report = library.last_rename
        assert moved == 2, moved
        assert report.failed == 0, report.failure
        assert report.gone == [victim.rel_path], report.gone
        after = rows(library)
        assert all(rel.startswith("b/") for rel, _status in after), after
        # والحالة تُقال كما قيست: ملفها ليس هناك، فلا تُعدّ سليمة.
        assert ("b/" + victim.rel_path[len("a/"):], "missing") in after, after
    finally:
        library.close()


def test_a_trashed_row_inside_the_category_keeps_its_status(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        entries = library.all_entries()
        library.trash(entries[0])
        library.rename_category("a", "b")
        after = rows(library)
        assert [status for _rel, status in after].count("trashed") == 1, after
        assert [status for _rel, status in after].count("ok") == 2, after
    finally:
        library.close()


def test_the_sentence_names_the_photo_whose_file_is_gone(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    try:
        victim = library.all_entries()[0]
        victim.path.unlink()

        instance._rename_category_dialog("a")
        dialog = page.dialogs[-1]
        dialog.content.controls[0].value = "b"
        dialog.actions[1].on_click(None)

        line = said(page)
        assert "أصبح اسم التصنيف «b»" in line, line
        assert "ملفها غائب من القرص" in line, line
        assert victim.name in line, line
        assert "انتقل صفّها وبياناتها محفوظة" in line, line
    finally:
        instance.thumbs.stop()
        library.close()
