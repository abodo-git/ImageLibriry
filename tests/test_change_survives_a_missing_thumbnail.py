"""تغيير حُفظ لا يُقال عنه «تعذّر» لأن مصغرةً لم تُبنَ بعده.

القصّ والتدوير والتسوية تُكتب في الفهرس وتُثبَّت، ثم تُبنى المصغرة. وكان فشل
بناء المصغرة يُرفع بعد التثبيت، فتصل إلى الشاشة جملة «تعذّر تدوير الصورة» عن
صورة دوّرت وفُتحت في اتجاهها الجديد - فيعيدها المستخدم أو يظنّ ما حفظه ضاع.

والفشل لا يُبتلع: يُسجَّل في قائمة فشل المصغرات، فيجده زرّ الإعادة ويقول سببه.
والمصغرة تُبنى من الأصل عند الطلب، فغيابها مؤقت.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_library(root: Path) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), (30, 90, 160)).save(
        folder / "2026-01-01_030405.jpg"
    )
    library = Library(root=root)
    library.scan()
    return library


def corrupt_the_photo(entry_path: Path) -> None:
    """صورة تالفة على القرص: فشل حقيقي من المسار الحقيقي، لا دالة محقونة."""
    entry_path.write_bytes(b"not an image at all" * 20)


def test_rotating_a_photo_whose_thumbnail_cannot_be_built_still_rotates(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        corrupt_the_photo(entry.path)

        library.rotate_entry(entry, 1)

        row = library.row(entry.rel_path)
        assert row is not None
        assert row["rotate"] == 1, "لم يُحفظ التدوير"
        assert entry.rotate == 1
        # ويُقال السبب حيث يُقرأ: قائمة فشل المصغرات، لا استثناء إلى الواجهة
        assert entry.rel_path in library.thumb_failure_map()
    finally:
        library.close()


def test_straightening_a_photo_whose_thumbnail_cannot_be_built_still_straightens(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        corrupt_the_photo(entry.path)

        library.set_angle(entry, 3.5)

        row = library.row(entry.rel_path)
        assert row is not None
        assert row["angle"] == 3.5
        assert entry.rel_path in library.thumb_failure_map()
    finally:
        library.close()


def test_a_crop_that_is_saved_is_not_undone_by_a_missing_fit_view(
    tmp_path: Path, monkeypatch
) -> None:
    """نصف الوحدة الآخر: المصغرة الكاملة تُبنى بعد تثبيت القصّ."""
    library = make_library(tmp_path)
    try:
        entry = library.all_entries()[0]
        calls = {"count": 0}

        def failing_fit(_self, item) -> Path | None:
            calls["count"] += 1
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(Library, "ensure_fit_thumbnail", failing_fit)
        library.make_thumbnail(entry, (0.1, 0.1, 0.9, 0.9))
        monkeypatch.undo()

        assert calls["count"] > 0, "لم تقع الحقنة، فالاختبار لا يقيس شيئاً"
        row = library.row(entry.rel_path)
        assert row is not None
        assert row["crop"] is not None, "ضاع القصّ المحفوظ"
        assert entry.crop is not None
        assert entry.rel_path in library.thumb_failure_map()
        # والمصغرة المربعة نفسها كُتبت: القصّ هو بناؤها، ولم يفشل
        assert entry.thumb_path is not None and entry.thumb_path.exists()
    finally:
        library.close()
