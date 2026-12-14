"""نقل صورة إلى تصنيف فيه ملف بالاسم نفسه: الرسالة تقول الاسم الجديد.

``move_to_category`` يزيد عدّاداً حتى يجد مكاناً (``IMG_0002_2.jpg``) ويحدّث
``rel_path``، والاسم المعروض لا يتغيّر. وكانت الرسالة تقول التصنيف وحده، فيبحث
المستخدم في التصنيف عن ملف باسم لا وجود له فيه، ويجد ملفاً آخر بالاسم نفسه.

والمقارنة باسم الملف لا بالمسار: المسار يتغيّر في كل نقل لأن التصنيف جزء منه،
فالمقارنة به تقول «تغيّر الاسم» عن كل نقل - وهو ما أسقطه اختبار قائم في
``test_ui_flows`` قبل أن يُدفع شيء.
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


def make_library(root: Path) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), (30, 90, 160)).save(folder / "IMG_0002.jpg")
    library = Library(root=root)
    library.scan()
    return library


def snacks(app) -> list[str]:
    return [
        dialog.content.value
        for dialog in app.page.dialogs
        if isinstance(dialog, ft.SnackBar)
    ]


def test_a_move_that_had_to_rename_the_file_says_the_new_name(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        category = library.create_category("سفر")
        # ملف آخر بالاسم نفسه في التصنيف الهدف
        Image.new("RGB", (200, 150), (200, 40, 40)).save(
            tmp_path / "Data" / category / "IMG_0002.jpg"
        )
        entry = library.all_entries()[0]
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()

        assert app._apply_move(entry, category) is True

        moved = library.entries[f"{category}/IMG_0002_2.jpg"]
        assert moved.path.name == "IMG_0002_2.jpg", "لم يقع التصادم، فلا يقيس الاختبار شيئاً"
        said = " ".join(snacks(app))
        assert "IMG_0002_2.jpg" in said, f"لم يُقل الاسم الجديد: {said}"
        assert "مشغولاً" in said
        assert f"إلى «{category}»" in said, "ضاع اسم التصنيف من الرسالة"
    finally:
        library.close()


def test_a_move_without_a_collision_says_only_the_category(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        category = library.create_category("سفر")
        entry = library.all_entries()[0]
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        assert app._apply_move(entry, category) is True
        said = " ".join(snacks(app))
        assert said.endswith(f"نُقلت الصورة إلى «{category}»"), said
        assert "مشغولاً" not in said, "قيل إن الاسم تغيّر ولم يتغيّر"
    finally:
        library.close()


def test_a_batch_move_counts_what_was_renamed(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        second = tmp_path / "Data" / "d" / "IMG_0003.jpg"
        Image.new("RGB", (200, 150), (40, 90, 30)).save(second)
        library.scan()
        category = library.create_category("سفر")
        Image.new("RGB", (200, 150), (10, 10, 10)).save(
            tmp_path / "Data" / category / "IMG_0002.jpg"
        )
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app.selected = {entry.rel_path: entry for entry in library.all_entries()}

        line = app._move_selection_to(category)

        assert "IMG_0002_2.jpg" in line, f"لم يُقل الاسم الجديد في الدفعة: {line}"
        assert "باسم آخر" in line
    finally:
        library.close()
