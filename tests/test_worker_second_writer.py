"""العامل الخلفي كاتبٌ ثانٍ على صفّ تكتبه الواجهة.

الواجهة تنقل الصورة إلى تصنيف آخر أو ترميها في السلة بينما العامل يبني
مصغرتها. الاسم المشتق من المسار يُحسب قبل البناء كان يهبط في مكان الصفّ لم
يعد يشير إليه: الملف في Thumbnails/a والصفّ يقول b، أو ملف لصورة لم تعد في
المكتبة أصلاً.

ما يُقاس هنا: أسماء الملفات المشتقة تتبع المسار الذي في الصفّ لحظة الكتابة،
والصورة التي غادرت المكتبة لا تترك ملفاً ولا سجلاً.
"""

from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

import core
from core import Library
from thumbs import ThumbWorker


def wait_until(predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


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
                # كاتب ثانٍ يزيل الصفّ وملفاته المشتقة في أثناء البناء — وهو ما
                # كانت ``forget`` تحاكيه؛ حُذفت في القرار 64 لأن البرنامج لا
                # يناديها، فبقي السيناريو نفسه (صفٌّ يزول تحت البناء) بكتابة
                # مباشرة، وقاعدة واحدة: من يزيل صفًا يُسقط ملفاته المشتقة.
                with library.conn:
                    library.conn.execute(
                        "DELETE FROM items WHERE rel_path = ?", (entry.rel_path,)
                    )
                library._drop_thumbs(entry.rel_path, entry)
                dict.pop(library.entries, entry.rel_path, None)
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


def test_a_move_during_the_preview_build_keeps_the_name_with_the_new_path(
    tmp_path: Path, monkeypatch
) -> None:
    """نقلٌ في أثناء بناء المعاينة: اسمها يتبع المسار الذي في الصفّ."""
    make_image(tmp_path / "Data" / "a" / "2026-09-11_101010.jpg")
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        library._drop_fit(entry)
        old_fit = library.fit_thumbnail_path_for(entry.rel_path)

        real = core.adjusted_picture
        moved = {"done": False}

        def move_lands_mid_build(image, rotate, angle):
            picture = real(image, rotate, angle)
            if not moved["done"]:
                moved["done"] = True
                library.move_to_category(entry, "b")
            return picture

        monkeypatch.setattr(core, "adjusted_picture", move_lands_mid_build)
        fit = library.ensure_fit_thumbnail(entry)
        monkeypatch.setattr(core, "adjusted_picture", real)

        assert moved["done"] is True, "لم يقع النقل في أثناء البناء"
        row = library.row(entry.rel_path)
        assert row is not None and row["fit"] is not None
        recorded = library.root / row["fit"]
        assert recorded.exists(), f"الصفّ يشير إلى {row['fit']} وهو غير موجود"
        assert recorded.name.startswith(
            library.fit_thumbnail_path_for(entry.rel_path).stem
        ), f"اسم المعاينة من المسار القديم: {recorded.name}"
        assert not recorded.name.startswith(old_fit.stem), (
            f"بقي اسم المعاينة من المسار القديم: {recorded.name}"
        )
        assert fit == recorded
    finally:
        library.close()


def test_a_photo_discarded_mid_build_is_not_logged_as_a_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """صورة تخلى عنها المستخدم في أثناء البناء: ليست فشلاً في قائمة الفشل."""
    make_image(tmp_path / "Data" / "a" / "2026-09-12_101010.jpg")
    library = Library(root=tmp_path, scan_now=False)
    worker = None
    try:
        library.scan()
        entry = library.all_entries()[0]

        real = core.adjusted_picture
        gone = {"done": False}

        def forget_lands_mid_build(image, rotate, angle):
            picture = real(image, rotate, angle)
            if not gone["done"]:
                gone["done"] = True
                # كاتب ثانٍ يزيل الصفّ وملفاته المشتقة في أثناء البناء — وهو ما
                # كانت ``forget`` تحاكيه؛ حُذفت في القرار 64 لأن البرنامج لا
                # يناديها، فبقي السيناريو نفسه (صفٌّ يزول تحت البناء) بكتابة
                # مباشرة، وقاعدة واحدة: من يزيل صفًا يُسقط ملفاته المشتقة.
                with library.conn:
                    library.conn.execute(
                        "DELETE FROM items WHERE rel_path = ?", (entry.rel_path,)
                    )
                library._drop_thumbs(entry.rel_path, entry)
                dict.pop(library.entries, entry.rel_path, None)
            return picture

        monkeypatch.setattr(core, "adjusted_picture", forget_lands_mid_build)
        worker = ThumbWorker(library)
        worker.request(entry)
        assert wait_until(lambda: gone["done"]), "لم يُحذف السجل في أثناء البناء"
        assert wait_until(lambda: worker.pending() == 0)
        worker.stop()
        monkeypatch.setattr(core, "adjusted_picture", real)

        assert worker.failed == 0, "العامل عدّ صورة تخلى عنها المستخدم فشلاً"
        assert len(library.thumb_failure_map()) == 0, (
            f"سُجّل فشل لصورة تخلى عنها المستخدم: {library.thumb_failure_map()}"
        )
    finally:
        if worker is not None:
            worker.stop()
        library.close()
