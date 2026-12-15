"""«حدّد كل ما في العرض»: المجموعة التي يعدّها الفلتر تُحدَّد بضغطة.

الشبكة تحمل 120 صورة، و«عرض المزيد» يضيف التالية. فمن رأى شريحة «تاريخ
مخمَّن (400)» كان يحتاج 400 نقرة ليصل إلى ما عدّه التطبيق له. والزرّ يحمل
عدد العرض نفسه، والمحدَّد بعده هو ذلك العدد - لا عدد الصفحة المحمَّلة.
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


def make_library(root: Path, count: int) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (200, 150), (30 + index * 20, 90, 160)).save(
            folder / f"IMG_000{index + 1}.jpg"
        )
    library = Library(root=root)
    library.scan()
    return library


def test_the_view_paths_are_the_whole_filter_not_a_page(tmp_path: Path) -> None:
    """المسارات كلها، والبحث يقلّصها كما يقلّص الشبكة."""
    library = make_library(tmp_path, 5)
    try:
        assert len(library.paths_in_view()) == 5
        assert library.paths_in_view(query="IMG_0003") == ["d/IMG_0003.jpg"]
        assert library.paths_in_view(category="d") != []
        assert library.paths_in_view(category="لا يوجد") == []
    finally:
        library.close()


def test_select_all_takes_every_photo_not_the_loaded_page(
    tmp_path: Path, monkeypatch
) -> None:
    """الصفحة المحمَّلة واحدة، والمحدَّد ثلاثة: الزرّ يعدّ العرض لا الصفحة."""
    library = make_library(tmp_path, 3)
    try:
        monkeypatch.setattr("ui.library.PAGE_SIZE", 1)
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.select_mode = True
        app._refresh_list()
        assert len(app.selected) == 0

        app._select_all_in_view()

        assert len(app.selected) == 3, sorted(app.selected)
        assert app._hidden_in_selection() == 0, "محدَّد خارج العرض بعد التحديد"
        labels = [
            control.content
            for control in app._selection_bar().content.controls
            if isinstance(control, ft.TextButton)
            and isinstance(control.content, str)
        ]
        assert any("3" in label and "حدّد كل ما في العرض" in label for label in labels), (
            labels
        )
    finally:
        library.close()


def test_select_all_follows_the_chip_not_the_library(tmp_path: Path) -> None:
    """وشريحة «تاريخ مخمَّن» تعرض صورتين: التحديد هو الصورتان لا الخمس."""
    library = make_library(tmp_path, 5)
    try:
        # الصور الخمس كلها بلا اسم مؤرَّخ، فكلها 'mtime' بعد الفحص: ثلاث
        # تُنسب إلى الاسم لتبقى صورتان مخمَّنتين فقط
        library.conn.execute("UPDATE items SET date_source = 'name'")
        for index in range(1, 3):
            library.conn.execute(
                "UPDATE items SET date_source = 'mtime' WHERE rel_path = ?",
                (f"d/IMG_000{index}.jpg",),
            )
        library.conn.commit()
        # ``load`` حُذف (قرار 64): الشاشة تُبنى على فهرس مفتوح من جديد.
        library.close()
        library = Library(root=tmp_path, scan_now=False)
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.select_mode = True
        app.guessed_date_only = True
        app._refresh_list()

        app._select_all_in_view()

        assert sorted(app.selected) == ["d/IMG_0001.jpg", "d/IMG_0002.jpg"], sorted(
            app.selected
        )
    finally:
        library.close()


def test_select_all_replaces_a_previous_selection_rather_than_adding(
    tmp_path: Path,
) -> None:
    """التحديد القديم لا يبقى مخفيّاً: الزرّ يحدّد ما في العرض، لا ما فيه وفي غيره."""
    library = make_library(tmp_path, 3)
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.select_mode = True
        app.query = "IMG_0002"
        app._refresh_list()
        app.selected = {entry.rel_path: entry for entry in library.all_entries()}
        assert app._hidden_in_selection() == 2

        app._select_all_in_view()

        assert sorted(app.selected) == ["d/IMG_0002.jpg"], sorted(app.selected)
        assert app._hidden_in_selection() == 0
    finally:
        library.close()


def test_an_empty_view_says_so_and_selects_nothing(tmp_path: Path) -> None:
    """عرض فارغ: لا تحديد صامت ولا رسالة نجاح كاذبة."""
    library = make_library(tmp_path, 2)
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.select_mode = True
        app.query = "لا شيء بهذا الاسم"
        app._refresh_list()
        app.selected = {"d/IMG_0001.jpg": library.all_entries()[0]}

        app._select_all_in_view()

        assert app.selected == {"d/IMG_0001.jpg": library.all_entries()[0]}, (
            "عرض فارغ ألغى تحديداً قائماً"
        )
    finally:
        library.close()


def test_the_guard_counts_what_it_would_select(tmp_path: Path) -> None:
    """حراسة: paths_in_view وعدّ الشبكة رقمان لنفس الشيء."""
    library = make_library(tmp_path, 4)
    try:
        _page, total = library.page_with_total(0, 10, None, "", None)
        assert len(library.paths_in_view()) == total
        _page, narrowed = library.page_with_total(0, 10, None, "IMG_0002", None)
        assert len(library.paths_in_view(query="IMG_0002")) == narrowed == 1
    finally:
        library.close()
