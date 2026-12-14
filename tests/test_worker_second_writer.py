"""العامل الخلفي كاتبٌ ثانٍ على صفّ تكتبه الواجهة.

الواجهة تنقل الصورة إلى تصنيف آخر أو ترميها في السلة بينما العامل يبني
مصغرتها. الاسم المشتق من المسار يُحسب قبل البناء كان يهبط في مكان الصفّ لم
يعد يشير إليه: الملف في Thumbnails/a والصفّ يقول b، أو ملف لصورة لم تعد في
المكتبة أصلاً.

ما يُقاس هنا: أسماء الملفات المشتقة تتبع المسار الذي في الصفّ لحظة الكتابة،
والصورة التي غادرت المكتبة لا تترك ملفاً ولا سجلاً.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

import core
from core import Library


def make_image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 200), (200, 40, 40)).save(path)
    return path


def test_a_move_during_the_build_keeps_the_files_with_the_new_path(
    tmp_path: Path, monkeypatch
) -> None:
    """نقلٌ في أثناء البناء: المصغرة والبطاقة والمعاينة كلها باسم المسار الجديد."""
    make_image(tmp_path / "Data" / "a" / "2026-09-09_101010.jpg")
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        old_thumb = library.thumbnail_path_for(entry.rel_path)

        real = core.adjusted_picture
        moved = {"done": False}

        def move_lands_mid_build(image, rotate, angle):
            picture = real(image, rotate, angle)
            if not moved["done"]:
                moved["done"] = True
                library.move_to_category(entry, "b")
            return picture

        monkeypatch.setattr(core, "adjusted_picture", move_lands_mid_build)
        assert library.ensure_thumbnail(entry) is not None
        monkeypatch.setattr(core, "adjusted_picture", real)

        assert moved["done"] is True, "لم يقع النقل في أثناء البناء"
        assert entry.rel_path == "b/2026-09-09_101010.jpg"
        row = library.row(entry.rel_path)
        assert row is not None
        thumb = library.root / row["thumb"]
        assert thumb.exists(), f"الصفّ يشير إلى {row['thumb']} وهو غير موجود"
        assert thumb == library.thumbnail_path_for(entry.rel_path), (
            f"اسم المصغرة من مسار آخر: {thumb.name}"
        )
        assert row["card"] is not None
        card = library.root / row["card"]
        assert card.exists(), f"الصفّ يشير إلى بطاقة غير موجودة: {row['card']}"
        assert card.parent == thumb.parent and card.name.startswith(
            thumb.stem + ".card"
        ), f"البطاقة من مسار آخر: {card.name}"
        assert not old_thumb.exists(), f"بقي ملف باسم المسار القديم: {old_thumb.name}"
    finally:
        library.close()


def test_a_photo_forgotten_during_the_build_leaves_no_file(
    tmp_path: Path, monkeypatch
) -> None:
    """سجلّ تُخُلّي عنه في أثناء البناء: لا مصغرة تُكتب لمسار لا صفّ له.

    ``forget`` هو الطريق الذي يُحذف فيه صفّ نهائياً (ملف مفقود يتخلى عنه
    المستخدم). الصورة التي غادرت الفهرس لا تترك ملفاً في Thumbnails ولا
    سجلاً في قائمة الفشل.
    """
    make_image(tmp_path / "Data" / "a" / "2026-09-10_101010.jpg")
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        old_rel_path = entry.rel_path
        old_thumb = library.thumbnail_path_for(old_rel_path)

        real = core.adjusted_picture
        gone = {"done": False}

        def forget_lands_mid_build(image, rotate, angle):
            picture = real(image, rotate, angle)
            if not gone["done"]:
                gone["done"] = True
                library.forget(entry)
            return picture

        monkeypatch.setattr(core, "adjusted_picture", forget_lands_mid_build)
        built = library.ensure_thumbnail(entry)
        monkeypatch.setattr(core, "adjusted_picture", real)

        assert gone["done"] is True, "لم يُحذف السجل في أثناء البناء"
        assert library.row(old_rel_path) is None, "الصفّ ما زال في الفهرس"
        assert built is None, "عُدّت مصغرة لصورة لم تعد في المكتبة"
        assert not old_thumb.exists(), "بقي ملف مصغرة لصورة لا سجل لها"
    finally:
        library.close()
