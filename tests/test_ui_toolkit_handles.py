"""طبقة الواجهة لا تمنع حذف الصورة التي تعرضها.

شاشة الإضافة وسقوط المعاينة إلى الأصل يعرضان مسار الأصل نفسه. قياس المقابض على
لينكس (/proc/self/fd) لم يمسك مقبضاً: الطبقة تقرأ وتغلق. هذا الاختبار يثبت
الشيء نفسه على ويندوز بالطريقة التي يراها المستخدم: النقل ثم الحذف من خارج
التطبيق وهما معروضان.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image
from test_ui_flows import FakePage

from core import Library
from main import ImageLibraryApp

pytestmark = pytest.mark.skipif(
    os.name != "nt", reason="مشاركة المقابض سلوك ويندوز، ولا يقاس على غيره"
)


def make_image(path: Path, color: tuple[int, int, int] = (30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), color).save(path, "JPEG", quality=90)
    return path


def _move_then_delete(photo: Path) -> None:
    moved = photo.with_name(photo.stem + "-منقول" + photo.suffix)
    photo.rename(moved)
    moved.unlink()


def test_the_add_form_does_not_block_deleting_the_photo_it_shows(tmp_path: Path) -> None:
    photo = make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_add_form(photo, datetime(2026, 5, 1, 10, 10, 10), "name")
        _move_then_delete(photo)
        assert not photo.exists()
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_preview_fallback_does_not_block_deleting_the_photo_it_shows(
    tmp_path: Path,
) -> None:
    photo = make_image(tmp_path / "Data" / "d" / "2026-05-02_101010.jpg", (90, 30, 30))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]

        def broken(_entry):
            raise RuntimeError("تعذّر تجهيز المعاينة")

        library.preview_path = broken
        instance.show_detail(entry)
        _move_then_delete(photo)
        assert not photo.exists()
    finally:
        instance.thumbs.stop()
        library.close()
