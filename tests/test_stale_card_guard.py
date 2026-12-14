"""الحارس ضد بطاقة مبنية من مصغرة قديمة: الرفض يُقاس، لا يُفترض.

العامل الخلفي يبني مصغرة وبطاقة، والمستخدم يقصّ صورته في الأثناء. الكتابة
المتأخرة كانت تضع بطاقة القص القديم في الصفّ: صورة خاطئة تُعرض كأنها صحيحة،
ولا شيء فيها يبدو غريباً.

هذا اختبار ضبط سالب: لا يثبت أن الطريق السليم يمرّ (ذاك يثبته غيره)، بل يثبت
أن الكتابة القديمة تُرفض، وأن القرص والصفّ يبقيان على البطاقة الجديدة.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_image(path: Path, size=(800, 600), color=(40, 90, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def test_a_card_built_from_a_stale_thumbnail_is_refused(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-08-01_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        old_card = entry.card_thumb
        assert old_card is not None and old_card.exists()

        # ما يقرأه العامل: بصمة الإعدادات وصورة المصغرة، قبل القص
        stale_stamp = library._thumb_stamp(library.row(entry.rel_path))
        with Image.open(entry.thumb_path) as image:
            old_picture = image.convert("RGB").copy()

        # القص يقع الآن: مصغرة جديدة وبطاقة جديدة
        library.make_thumbnail(entry, (0.25, 0.25, 0.75, 0.75))
        new_card = entry.card_thumb
        assert new_card is not None and new_card != old_card
        assert new_card.exists()

        before_files = {p for p in new_card.parent.iterdir() if p.is_file()}

        # العامل يكتب الآن بطاقته المبنية من المصغرة القديمة
        refused = library._write_card(
            entry, entry.thumb_path, old_picture, stamp=stale_stamp
        )

        assert refused is None, "قُبلت بطاقة مبنية من مصغرة قديمة"
        assert entry.card_thumb == new_card, "البطاقة في الذاكرة عادت إلى القديمة"
        row = library.row(entry.rel_path)
        assert row is not None and Path(row["card"]).name == new_card.name, (
            f"الصفّ يشير إلى {row['card']} لا إلى {new_card.name}"
        )
        assert new_card.exists(), "البطاقة الجديدة اختفت"
        after_files = {p for p in new_card.parent.iterdir() if p.is_file()}
        assert after_files == before_files, "كُتب ملف بطاقة رغم الرفض"
    finally:
        library.close()


def test_a_fit_view_built_from_a_stale_thumbnail_is_refused(tmp_path: Path) -> None:
    """نسخة العرض من نفس العائلة: مصغرة تُقرأ، ثم قصّ، ثم كتابة قديمة.

    الضبط سالب هنا أيضاً: لا يكفي أن يمرّ الطريق السليم، بل يجب أن تُرفض
    الكتابة القديمة ويبقى الملف على القرص كما هو.
    """
    make_image(tmp_path / "Data" / "d" / "2026-08-02_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        fit = library.ensure_fit_thumbnail(entry)
        assert fit is not None and fit.exists()

        stale_stamp = library._thumb_stamp(library.row(entry.rel_path))
        with Image.open(fit) as image:
            old_picture = image.convert("RGB").copy()

        library.make_thumbnail(entry, (0.2, 0.2, 0.8, 0.8))
        current_fit = entry.fit_view
        before_files = {p for p in fit.parent.iterdir() if p.is_file()}

        refused = library._write_fit_view(
            entry,
            old_picture,
            library.fit_thumbnail_path_for(entry.rel_path),
            stamp=stale_stamp,
        )

        assert refused is None, "قُبلت نسخة عرض مبنية من مصغرة قديمة"
        assert entry.fit_view == current_fit, "نسخة العرض في الذاكرة تغيّرت"
        row = library.row(entry.rel_path)
        expected = Path(row["fit"]).name if row["fit"] else None
        assert expected == (current_fit.name if current_fit else None), (
            f"الصفّ يشير إلى {row['fit']} لا إلى {current_fit}"
        )
        after_files = {p for p in fit.parent.iterdir() if p.is_file()}
        assert after_files == before_files, "كُتب ملف نسخة عرض رغم الرفض"
    finally:
        library.close()


def test_a_refused_card_leaves_no_stale_reference_and_rebuilds_right(
    tmp_path: Path, monkeypatch
) -> None:
    """بطاقة مرفوضة لا تُترك قديمة معلّقة: تُسقط، ويُبنى الصحيح تالياً.

    الرفض يُوقَع داخل المسار الحقيقي: `_record_thumb_stamp` يعيد بصمة لا
    تطابق الصفّ، فيرفض `_write_card` الكتابة، ويجب أن يجد المنادي نفسه بلا
    بطاقة بدل بطاقة قصٍّ سابق معلّقة إلى ما لا نهاية.
    """
    make_image(tmp_path / "Data" / "d" / "2026-08-03_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        old_card = entry.card_thumb
        assert old_card is not None and old_card.exists()

        real_record = library._record_thumb_stamp

        def stale_record(target, stamp=None):
            real_record(target, stamp)
            return "بصمة-قديمة"

        monkeypatch.setattr(library, "_record_thumb_stamp", stale_record)
        library.make_thumbnail(entry, (0.3, 0.3, 0.7, 0.7))

        assert entry.card_thumb is None, "بقيت إشارة إلى بطاقة قديمة"
        row = library.row(entry.rel_path)
        assert row is not None and row["card"] is None, (
            f"الصفّ ما زال يشير إلى {row['card']}"
        )

        monkeypatch.setattr(library, "_record_thumb_stamp", real_record)
        rebuilt = library.ensure_thumbnail(entry)
        assert rebuilt is not None
        assert entry.card_thumb is not None and entry.card_thumb.exists()
        assert entry.card_thumb != old_card, "أُعيدت البطاقة القديمة"
        with Image.open(entry.card_thumb) as card_image:
            assert card_image.size == (320, 240)
    finally:
        library.close()
