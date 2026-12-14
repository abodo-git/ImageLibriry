"""صورة تعود من السلة باسم ملف آخر: الرسالة تقول الاسم الجديد.

الخسارة: من يُفرغ صورة ثم يستعيدها، تعود ``IMG_0002_2.jpg`` لأن الاسم كان
مشغولاً، والاسم المعروض لا يتغيّر - فبطاقتان على الشاشة بالتسمية نفسها
وإحداهما ملف آخر على القرص، ولا شيء يقول ذلك. والموضع الوحيد الذي كان يمكن
أن يقول الاسم الجديد كان يقول الاسم المحفوظ.

والقياس على القرص لا على الكائن: الاختبار يفحص اسم الملف الذي وُجد فعلاً.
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


def test_a_restored_photo_that_had_to_be_renamed_says_its_new_name(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        library.trash(library.entries[rel_path])
        # ملف آخر بالاسم نفسه في Data: الاستعادة لا تجد مكاناً بالاسم القديم
        Image.new("RGB", (200, 150), (200, 40, 40)).save(
            tmp_path / "Data" / "d" / "IMG_0002.jpg"
        )

        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        entry = library.trashed_entries()[0]
        assert app._apply_restore(entry) is True

        restored = library.entries["d/IMG_0002_2.jpg"]
        assert restored.path.name == "IMG_0002_2.jpg", "لم يقع التصادم، فلا يقيس الاختبار شيئاً"
        said = " ".join(snacks(app))
        assert "IMG_0002_2.jpg" in said, f"الرسالة لم تسمّ الاسم الجديد: {said}"
        assert "الاسم كان مشغولاً" in said
    finally:
        library.close()


def test_a_restore_without_a_collision_says_the_plain_sentence(
    tmp_path: Path,
) -> None:
    """ولا يُقال «الاسم كان مشغولاً» حين لم يكن: الجملة تصف ما جرى."""
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        library.trash(library.entries[rel_path])
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        assert app._apply_restore(library.trashed_entries()[0]) is True
        said = " ".join(snacks(app))
        assert "IMG_0002" in said
        assert "مشغولاً" not in said
    finally:
        library.close()


def test_the_batch_undo_counts_what_came_back_under_another_name(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        second = tmp_path / "Data" / "d" / "IMG_0003.jpg"
        Image.new("RGB", (200, 150), (40, 90, 30)).save(second)
        library.scan()
        entries = library.all_entries()
        for entry in entries:
            library.trash(entry)
        # الاسم الأول صار مشغولاً
        Image.new("RGB", (200, 150), (10, 10, 10)).save(
            tmp_path / "Data" / "d" / "IMG_0002.jpg"
        )

        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        app._undo_batch_trash(library.trashed_entries())

        said = " ".join(snacks(app))
        assert "IMG_0002_2.jpg" in said, f"لم يُقل الاسم الجديد في الدفعة: {said}"
        assert "باسم آخر" in said
    finally:
        library.close()
