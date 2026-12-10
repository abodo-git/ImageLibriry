"""قاعدة: بطاقة الصورة ومصغرتها الكاملة تتبعانها حين تُنقل بين التصنيفات.

اسمهما مشتق من اسم المصغرة، وهو مشتق من المسار. تركهما في مكانهما يبقي في
Thumbnails ملفات لا تخصّ صورة، ويترك عمود الفهرس يشير إلى اسم لا علاقة له
بالمسار الجديد: بعد نقل مئة صورة يصير المجلد أرشيفاً لا يعرف أحد لمن فيه.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def photo_with_derived_files(tmp_path: Path) -> tuple[Library, object]:
    path = tmp_path / "Data" / "طبيعة" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (120, 90), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    entry = library.entries["طبيعة/2026-09-01_101010.jpg"]
    library.ensure_thumbnail(entry)
    return library, entry


def test_moving_a_photo_carries_its_card_and_full_thumbnail(tmp_path: Path) -> None:
    library, entry = photo_with_derived_files(tmp_path)
    try:
        old_thumb = entry.thumb_path
        old_card = entry.card_thumb
        old_fit = library.fit_thumbnail(entry)
        assert old_card is not None and old_card.exists(), "لا بطاقة قبل النقل"
        assert old_fit is not None and old_fit.exists(), "لا مصغرة كاملة قبل النقل"

        moved = library.move_to_category(entry, "جبال")

        assert moved.card_thumb is not None and moved.card_thumb.exists()
        assert moved.card_thumb != old_card
        assert not old_card.exists(), "بطاقة بالاسم القديم بقيت في Thumbnails"
        assert moved.thumb_path is not None and not old_thumb.exists()

        row = library.row(moved.rel_path)
        assert row is not None
        assert row["card"] and (tmp_path / row["card"]).exists()
        assert (tmp_path / row["card"]).parent.name == "جبال"

        new_fit = library.fit_thumbnail(moved)
        assert new_fit is not None and new_fit.exists(), "المصغرة الكاملة لم تنتقل"
        assert not old_fit.exists(), "مصغرة كاملة بالاسم القديم بقيت"
        assert new_fit.parent.name == "جبال"
        leftovers = [p.name for p in (tmp_path / "Thumbnails" / "طبيعة").iterdir()]
        assert leftovers == [], f"ملفات بقيت في مجلد التصنيف القديم: {leftovers}"
    finally:
        library.close()


def test_the_moved_files_are_found_after_reopening(tmp_path: Path) -> None:
    library, entry = photo_with_derived_files(tmp_path)
    moved_rel = ""
    try:
        moved_rel = library.move_to_category(entry, "جبال").rel_path
    finally:
        library.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        again = reopened.entries[moved_rel]
        assert again.thumb_path is not None and again.thumb_path.exists()
        assert again.card_thumb is not None and again.card_thumb.exists()
        fit = reopened.fit_thumbnail(again)
        assert fit is not None and fit.exists()
    finally:
        reopened.close()
