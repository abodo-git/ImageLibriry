"""قاعدة: اسم مشغول في تصنيف الهدف — صورتان مختلفتان، والصورة نفسها.

التصادم أخطر من الفشل: الفشل يعلن نفسه، والتصادم يكتب فوق صورة موجودة بصمت.
والحالتان مختلفتان في الحكم:
- اسم مشغول بصورة أخرى: يُنقل الملف باسم جديد، ويبقى الموجود كما هو، والرسالة
  تسمّي الاسمين.
- اسم مشغول بالصورة نفسها: لا نسخة ثانية على القرص، ويُقال إنها موجودة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, UserFacingValueError
from ui.theme import DANGER


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def photos(root: Path) -> None:
    Image.new("RGB", (120, 90), (30, 90, 160)).save(root / "Data" / "d" / "IMG_0002.jpg")
    Image.new("RGB", (120, 90), (200, 40, 40)).save(
        root / "Data" / "b" / "IMG_0002.jpg"
    )


def library_with_busy_name(tmp_path: Path) -> Library:
    (tmp_path / "Data" / "d").mkdir(parents=True)
    (tmp_path / "Data" / "b").mkdir(parents=True)
    photos(tmp_path)
    library = Library(root=tmp_path)
    library.scan()
    return library


def build(library: Library):
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app


def last_snack_bar(app) -> ft.SnackBar:
    for dialog in reversed(app.page.dialogs):
        if isinstance(dialog, ft.SnackBar):
            return dialog
    raise AssertionError("لا رسالة عابرة")


def last_snack(app) -> str:
    return last_snack_bar(app).content.value


def test_a_busy_name_with_another_photo_gets_a_new_name_and_leaves_it_alone(
    tmp_path: Path,
) -> None:
    library = library_with_busy_name(tmp_path)
    try:
        app = build(library)
        occupant = tmp_path / "Data" / "b" / "IMG_0002.jpg"
        occupant_bytes = occupant.read_bytes()
        occupant_hash = library.row("b/IMG_0002.jpg")["content_hash"]
        entry = library.entries["d/IMG_0002.jpg"]
        moved_bytes = entry.path.read_bytes()
        assert occupant_bytes != moved_bytes

        assert app._apply_move(entry, "b") is True

        assert occupant.read_bytes() == occupant_bytes, "كُتب فوق الصورة الموجودة"
        assert library.row("b/IMG_0002.jpg")["content_hash"] == occupant_hash
        landed = tmp_path / "Data" / "b" / "IMG_0002_2.jpg"
        assert landed.exists() and landed.read_bytes() == moved_bytes
        assert not (tmp_path / "Data" / "d" / "IMG_0002.jpg").exists()

        said = last_snack(app)
        assert "IMG_0002_2.jpg" in said, said
        assert "IMG_0002.jpg" in said, f"الاسم المشغول لم يُسمَّ: {said}"
        assert "مشغولاً بملف آخر" in said, said
    finally:
        library.close()


def test_a_busy_name_with_the_same_photo_says_so_and_copies_nothing(
    tmp_path: Path,
) -> None:
    library = library_with_busy_name(tmp_path)
    try:
        app = build(library)
        # الاسم في الهدف يحمل الصورة نفسها بالبايتات: نسخها هناك تكرار صامت.
        twin = tmp_path / "Data" / "b" / "IMG_0002.jpg"
        source = tmp_path / "Data" / "d" / "IMG_0002.jpg"
        twin.write_bytes(source.read_bytes())
        twin_bytes = twin.read_bytes()
        entry = library.entries["d/IMG_0002.jpg"]

        assert app._apply_move(entry, "b") is False, "قيل «نُقلت» والملف لم يُنقل"

        assert source.exists(), "الملف غادر مكانه رغم أن الهدف فيه الصورة نفسها"
        assert twin.read_bytes() == twin_bytes
        names = sorted(path.name for path in (tmp_path / "Data" / "b").iterdir())
        assert names == ["IMG_0002.jpg"], names
        assert library.row("d/IMG_0002.jpg") is not None, "الصفّ تحرّك بلا نقل"

        said = last_snack(app)
        assert "نفسها موجودة" in said, said
        assert "لم تُنقل" in said, said
        assert "IMG_0002.jpg" in said, said
        # وتُقال تفسيراً لا خطأً: هذا ليس عطلاً، بل صورة موجودة أصلاً.
        assert last_snack_bar(app).bgcolor != DANGER, (
            "قيلت كرسالة فشل، وهي ليست فشلاً"
        )
    finally:
        library.close()


def test_the_core_refuses_to_create_a_second_copy(tmp_path: Path) -> None:
    """من ينادي النواة مباشرة لا يحصل على نسخة ثانية صامتة."""
    library = library_with_busy_name(tmp_path)
    try:
        twin = tmp_path / "Data" / "b" / "IMG_0002.jpg"
        source = tmp_path / "Data" / "d" / "IMG_0002.jpg"
        twin.write_bytes(source.read_bytes())
        entry = library.entries["d/IMG_0002.jpg"]

        with pytest.raises(UserFacingValueError) as raised:
            library.move_to_category(entry, "b")

        assert "نفسها موجودة" in str(raised.value), str(raised.value)
        assert "IMG_0002.jpg" in str(raised.value)
        assert source.exists() and twin.exists()
        assert sorted(path.name for path in (tmp_path / "Data" / "b").iterdir()) == [
            "IMG_0002.jpg"
        ]
    finally:
        library.close()


def test_the_batch_line_names_both_names(tmp_path: Path) -> None:
    library = library_with_busy_name(tmp_path)
    try:
        app = build(library)
        entry = library.entries["d/IMG_0002.jpg"]
        app.selected = {entry.rel_path: entry}

        line = app._move_selection_to("b")

        assert "IMG_0002_2.jpg" in line, line
        assert "بدل" in line and "IMG_0002.jpg" in line, f"الاسمان لم يُقالا: {line}"
    finally:
        library.close()
