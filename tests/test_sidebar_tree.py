"""قاعدة: الشريط الجانبي شجرة لا قائمة مسطّحة، وكل عقدة تُرشّح، وقسمه يُخفى ويُظهر.

التصنيف مجلد على القرص، و«طبيعة/جبال» كان بطاقة مستقلة عن «طبيعة» بلا أب. الشجرة
تُبنى من المسارات نفسها، والسهم يفتح ويطوي وحده، والنقر على البطاقة يُرشّح كما
كان - أبٌ يفتح فقط بلا ترشيح انحدار. وحالة إخفاء القسم تُحفظ مع إعدادات
المستخدم، فتعود كما تركها بعد إقلاع.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import core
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
    parts: list[str] = []
    for node in walk(control):
        if isinstance(node, ft.Text):
            parts.append(str(node.value))
        content = getattr(node, "content", None)
        if isinstance(content, str):
            parts.append(content)
    return " ".join(parts)


def library_with_tree(tmp_path: Path) -> Library:
    for index, rel in enumerate(
        (
            "طبيعة/جبال/2026-09-01_101010.jpg",
            "طبيعة/2026-09-02_101010.jpg",
            "طبيعة/بحار/2026-09-03_101010.jpg",
            "أشخاص/2026-09-04_101010.jpg",
        )
    ):
        path = tmp_path / "Data" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (160, 120), (30 + index * 20, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def open_app(library: Library):
    return app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)


def finish(instance, library: Library) -> None:
    instance.thumbs.stop()
    library.close()


def test_the_tree_nests_children_under_their_parent(tmp_path: Path) -> None:
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        visible = instance._visible_nodes(library.category_tree())
        assert [(node.path, depth) for node, depth in visible] == [
            ("أشخاص", 0),
            ("طبيعة", 0),
            ("طبيعة/بحار", 1),
            ("طبيعة/جبال", 1),
        ]
    finally:
        finish(instance, library)


def test_collapsing_a_parent_hides_its_children_and_keeps_it(
    tmp_path: Path,
) -> None:
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        instance._toggle_category("طبيعة")
        visible = [node.path for node, _depth in instance._visible_nodes(
            library.category_tree()
        )]
        assert visible == ["أشخاص", "طبيعة"], "الطفل بقي ظاهراً أو اختفى الأب"
        instance._toggle_category("طبيعة")
        assert "طبيعة/جبال" in [
            node.path for node, _depth in instance._visible_nodes(
                library.category_tree()
            )
        ]
    finally:
        finish(instance, library)


def test_a_parent_still_filters_its_whole_subtree(tmp_path: Path) -> None:
    """أبٌ يفتح فقط بلا ترشيح انحدار: النقر عليه يُرشّح صوره وصور فروعه."""
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        instance._select_category("طبيعة")
        assert instance.active_category == "طبيعة"
        assert len(library.search("", category="طبيعة")) == 3
    finally:
        finish(instance, library)


def test_the_section_hides_and_comes_back_and_survives_a_restart(
    tmp_path: Path, monkeypatch
) -> None:
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        assert instance._categories_section_open() is True
        shown = said(instance._build_sidebar())
        assert "جبال" in shown, "الشجرة لم تُرسم في البداية"

        instance._toggle_categories_section()
        hidden_control = instance._build_sidebar()
        hidden = said(hidden_control)
        assert "جبال" not in hidden, "القسم بقي ظاهراً بعد إخفائه"
        assert "الكل" not in hidden, "بطاقات التصنيف بقيت معروضة"
        assert hidden_control.width == 52, (
            "الشريط لم ينكمش، فالشبكة لا تكسب عرضه وهو مخفي"
        )
        assert instance._categories_section_open() is False

        again = open_app(library)
        try:
            assert again._categories_section_open() is False, (
                "الحالة لم تُحفظ، فتعود مع كل إقلاع"
            )
            assert "جبال" not in said(again._build_sidebar())
            again._toggle_categories_section()
            assert "جبال" in said(again._build_sidebar()), "لم يُظهره مرة أخرى"
        finally:
            again.thumbs.stop()
    finally:
        finish(instance, library)


def test_collapsing_a_node_repaints_the_sidebar_itself(tmp_path: Path) -> None:
    """الطي كان يغيّر الحالة ويترك الشريط كما هو: الأرقام وحدها كانت تتجدّد."""
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        before = instance.sidebar_host.content
        instance._toggle_category("طبيعة")
        after = instance.sidebar_host.content
        assert after is not before, "الشريط لم يُستبدل، فالسهم لا يظهر له أثر"
        assert "جبال" not in said(after)
        assert "طبيعة" in said(after), "الأب اختفى مع أبنائه"
    finally:
        finish(instance, library)


def test_the_delete_dialog_states_the_count_and_the_subcategories(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        instance._delete_category_dialog("طبيعة")
        shown = said(instance.page.dialogs[-1])
        assert "3 صور" in shown, f"العدد ليس في الحوار: {shown}"
        assert "طبيعة/جبال" in shown and "طبيعة/بحار" in shown
        assert "السلة" in shown, "الحوار لا يقول إلى أين تذهب الصور"
    finally:
        finish(instance, library)


def test_deleting_a_category_says_where_the_photos_went(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        line = instance._delete_category_now("طبيعة")
        assert "3 صور" in line and "السلة" in line, line
        assert not (tmp_path / "Data" / "طبيعة").exists()
    finally:
        finish(instance, library)


def test_bulk_move_reports_one_line_with_the_count(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_tree(tmp_path)
    instance = open_app(library)
    try:
        library.create_category("مشاهد")
        picks = [entry for entry in library.search("", category="طبيعة")][:2]
        for entry in picks:
            instance.selected[entry.rel_path] = entry
        line = instance._move_selection_to("مشاهد")
        assert "نُقلت" in line and "صورتان" in line, line
        assert not instance.selected, "التحديد بقي بعد النقل"
        moved = library.search("", category="مشاهد")
        assert len(moved) == 2, "لم تُنقل الصور فعلاً"
    finally:
        finish(instance, library)
