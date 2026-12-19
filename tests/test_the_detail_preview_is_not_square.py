"""المعاينة الكاملة تحفظ نسبة الصورة: التفاصيل لا تعرض صورة عريضة مربّعة.

قيست العلّة في سباق اختبار التكبير (19 ديسمبر): كان بناء المصغرة المربّعة يكتب
«المصغرة الكاملة» من **صندوق المربّع نفسه** الذي قصّه للمصغرة، فتُحفظ المعاينة
مربّعة. الأثر على الشاشة: من يفتح صورة أفقية يرى طرفيها مقطوعين في التفاصيل،
ويظن أن القصّ الذي لم يطلبه قد وقع. والقياس: صورة 400×250 كانت تُكتب معاينتها
250×250.

والعلّة كانت تُظهر نفسها في اختبار آخر كسقوط متقطّع، لأن الاختبار يقارن مقاس
المعاينة قبل بناء المصغرة وبعده، فإن سبق البناءُ القياسَ اختلف المقاس بلا سبب
ظاهر. فالحارس هنا يقيس النسبة على الملف المكتوب، لا على توقيت.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def library_with(tmp_path: Path, size: tuple[int, int]) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (40, 90, 140)).save(folder / "2026-09-01_101010.jpg")
    return Library(root=tmp_path)


def aspect(path: Path) -> float:
    with Image.open(path) as image:
        return image.width / image.height


def test_the_thumbnail_builder_writes_a_preview_in_the_photo_aspect(
    tmp_path: Path,
) -> None:
    """البناء الذي يصنع المصغّرة المربّعة يكتب المعاينة بنسبة الصورة."""
    library = library_with(tmp_path, (400, 250))
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        view = library.fit_thumbnail(entry)
        assert view is not None, "لم تُكتب معاينة كاملة بعد بناء المصغرة"

        with Image.open(view) as image:
            assert (image.width, image.height) != (image.height, image.height), (
                f"المعاينة مربّعة {image.size}: قُصّت من صندوق المصغّرة"
            )
            assert image.width > image.height, image.size

        assert abs(aspect(view) - 400 / 250) < 0.02, aspect(view)
    finally:
        library.close()


def test_the_square_thumbnail_itself_stays_square(tmp_path: Path) -> None:
    """والمصغّرة تبقى مربّعة: الإصلاح في المعاينة وحدها، لا في الشبكة."""
    library = library_with(tmp_path, (400, 250))
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        with Image.open(thumb) as image:
            assert image.width == image.height, image.size
    finally:
        library.close()
