"""بصمة المصغرة تصف ما في الملف، لا ما في الصفّ بعد الكتابة.

عطلان من عائلة واحدة:
- القصّ يسجّل البصمة قبل أن يحدّث الصفّ، فتُعرض «مصغرتها بُنيت بإعدادات غير
  حالية» عن صورة قُصّت للتوّ، ويُطلب إعادة بنائها بلا سبب.
- العامل يقرأ الإعدادات، ويقصّ المستخدم في الأثناء، ثم يكتب العامل بكسلاته
  القديمة فوق المصغرة الصحيحة ويسجّل بصمة الصفّ الجديدة: صورة القص القديم
  تُعرض كأنها الجديدة، ولا شيء يعيد بناءها لأن الصفّ يقول إنها حديثة.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from core import Library


def two_tone(path: Path) -> Path:
    """نصف أحمر ونصف أزرق: قصّان مختلفان لا يعطيان البكسلات نفسها."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (400, 200), (200, 40, 40))
    right = Image.new("RGB", (200, 200), (40, 40, 200))
    image.paste(right, (200, 0))
    image.save(path)
    return path


def test_a_crop_leaves_the_stamp_describing_the_file(tmp_path: Path) -> None:
    """بعد القصّ: لا صورة تُبلَّغ كمصغرة بإعدادات قديمة، والبصمة تطابق الصفّ."""
    two_tone(tmp_path / "Data" / "s" / "2026-09-01_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        assert library.integrity_report().stale_settings == []

        library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

        report = library.integrity_report()
        assert report.stale_settings == [], (
            f"مصغرة قُصّت للتوّ تُبلَّغ كقديمة: {report.stale_settings}"
        )
        row = library.row(entry.rel_path)
        assert row is not None
        assert row["thumb_stamp"] == library._thumb_stamp(row)
    finally:
        library.close()


def test_a_build_that_races_a_crop_does_not_overwrite_it(
    tmp_path: Path, monkeypatch
) -> None:
    """قصّ يقع في أثناء بناء العامل: تبقى مصغرة القصّ، ولا تُسجَّل القديمة حالية."""
    two_tone(tmp_path / "Data" / "s" / "2026-09-02_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        assert library.row(entry.rel_path)["thumb"] is None

        real_crop = Image.Image.crop
        state = {"cropped": False}

        def crop_lands_after_the_settings_are_read(self, box, *args, **kwargs):
            # القصّ يقع بعد أن قرأ العامل إعداداته وحسب مستطيلها، وقبل أن
            # يكتب بايتاته: هذه هي النافذة التي كان العامل يكتب فيها قديماً.
            if not state["cropped"]:
                state["cropped"] = True
                library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
            return real_crop(self, box, *args, **kwargs)

        monkeypatch.setattr(Image.Image, "crop", crop_lands_after_the_settings_are_read)
        built = library.ensure_thumbnail(entry)
        monkeypatch.setattr(Image.Image, "crop", real_crop)

        assert state["cropped"] is True, "لم يقع القصّ في أثناء البناء"
        assert built is not None and built.exists()
        # ما في الملف هو القصّ (أحمر كله)، لا المربّع الأوسط (أحمر وأزرق)
        with Image.open(built) as thumb:
            pixels = thumb.convert("RGB")
            right = pixels.getpixel((pixels.width - 1, pixels.height // 2))
        assert right[0] > right[2], (
            f"كُتبت مصغرة القصّ القديم فوق الجديدة: آخر بكسل {right}"
        )
        assert library.integrity_report().stale_settings == [], (
            "الصفّ يقول إن مصغرة القصّ القديم حالية"
        )
    finally:
        library.close()


def test_a_preview_built_before_a_crop_is_not_recorded_as_current(
    tmp_path: Path, monkeypatch
) -> None:
    """المصغرة الكاملة (نسخة العرض) لها العطل نفسه: القديمة لا تُسجَّل حالية."""
    two_tone(tmp_path / "Data" / "s" / "2026-09-03_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        library._drop_fit(entry)
        assert library.fit_thumbnail(entry) is None

        real_crop = Image.Image.crop
        state = {"cropped": False}

        def crop_lands_after_the_settings_are_read(self, box, *args, **kwargs):
            if not state["cropped"]:
                state["cropped"] = True
                library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
            return real_crop(self, box, *args, **kwargs)

        monkeypatch.setattr(Image.Image, "crop", crop_lands_after_the_settings_are_read)
        fit = library.ensure_fit_thumbnail(entry)
        monkeypatch.setattr(Image.Image, "crop", real_crop)

        assert state["cropped"] is True, "لم يقع القصّ في أثناء البناء"
        assert fit is not None and fit.exists()
        with Image.open(fit) as preview:
            pixels = preview.convert("RGB")
            right = pixels.getpixel((pixels.width - 1, pixels.height // 2))
        assert right[0] > right[2], (
            f"نسخة العرض تحمل القصّ القديم: آخر بكسل {right}"
        )
        row = library.row(entry.rel_path)
        assert row is not None and row["fit"] is not None
        assert Path(library.root / row["fit"]).name == fit.name, (
            f"الصفّ يشير إلى {row['fit']} لا إلى {fit.name}"
        )
        assert library.integrity_report().stale_settings == []
    finally:
        library.close()


def test_a_give_up_preview_is_flagged_so_it_is_rebuilt(
    tmp_path: Path, monkeypatch
) -> None:
    """نسخة العرض المكتوبة بعد ثلاث محاولات فاشلة لا تُسجَّل حالية.

    تُكتب لأن القديم خير من لا شيء، لكن الصفّ يجب أن يقول إنها بُنيت بإعدادات
    غير الحالية، وإلا بقيت صورة القص المهجور تُعرض كأنها الجديدة إلى الأبد.
    """
    two_tone(tmp_path / "Data" / "s" / "2026-09-04_101010.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        library._drop_fit(entry)
        assert library.fit_thumbnail(entry) is None

        def set_crop(crop):
            entry.crop = crop
            library._touch(
                entry.rel_path, crop=json.dumps(crop) if crop else None
            )
            library.conn.commit()

        real_crop = Image.Image.crop
        # قصّان ثم إلغاء القصّ: ثلاث تغييرات، ولا واحدة منها تكتب نسخة عرض،
        # فكل محاولة تجد الصفّ مختلفاً وتنتهي المحاولات الثلاث.
        steps = [[0, 0, 200, 200], [200, 0, 400, 200], None]
        state = {"taken": 0}

        def settings_move_under_every_attempt(self, box, *args, **kwargs):
            index = state["taken"]
            state["taken"] += 1
            if index < len(steps):
                set_crop(steps[index])
            return real_crop(self, box, *args, **kwargs)

        monkeypatch.setattr(
            Image.Image, "crop", settings_move_under_every_attempt
        )
        fit = library.ensure_fit_thumbnail(entry)
        monkeypatch.setattr(Image.Image, "crop", real_crop)

        assert state["taken"] >= 3, "لم تُستهلك المحاولات الثلاث"
        assert fit is not None and fit.exists(), "بقيت التفاصيل بلا نسخة عرض"
        report = library.integrity_report()
        assert report.stale_settings, (
            "نسخة عرض مهجورة تُسجَّل حالية: لن يعيد بناءها شيء"
        )

        # الإصلاح يعيد بناء الاثنين، فتصير نسخة العرض مطابقة للصفّ
        assert library.rebuild_thumbnail(entry) is True
        with Image.open(library.fit_thumbnail(entry)) as preview:
            pixels = preview.convert("RGB")
            left = pixels.getpixel((1, pixels.height // 2))
            right = pixels.getpixel((pixels.width - 2, pixels.height // 2))
        assert left[0] > left[2] and right[2] > right[0], (
            f"نسخة العرض بعد الإصلاح لا تطابق الصورة بلا قصّ: {left} {right}"
        )
        assert library.integrity_report().stale_settings == []
    finally:
        library.close()
