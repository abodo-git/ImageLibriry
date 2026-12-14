"""قاعدة: لا يكتب البرنامج فوق ملف لم ينشئه، والاسم المشغول يُعطى اسماً جديداً.

الكتابة فوق ملف أخطر من الحذف لأنه لا يترك أثراً: الملف موجود بعدها، فقط ليس
هو. والمواضع التي تكتب داخل Data كانت تختار اسماً حرّاً بحلقة `while
exists()`، ولم يكن أحد يقيس أن الملف الموجود لم يُمسّ — يقاس الاسم الجديد، لا
البايتات. والاستيراد لم يكن مقيساً فيه هذا أصلاً.

كل تأكيد هنا على بايتات ملف موجود: قبل وبعد.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (80, 60), color).save(path)
    return path


def test_importing_a_name_that_is_taken_keeps_the_existing_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lib"
    existing = make_image(root / "Data" / "holiday.jpg", (10, 20, 30))
    existing_bytes = existing.read_bytes()
    library = Library(root=root)
    try:
        incoming = make_image(tmp_path / "outside" / "holiday.jpg", (200, 40, 40))
        incoming_bytes = incoming.read_bytes()
        assert incoming_bytes != existing_bytes

        # import_files يضع في الجذر: الاسم نفسه الموجود في Data.
        report = library.import_files([incoming])

        assert report.added == 1, report
        assert existing.read_bytes() == existing_bytes, "كُتب فوق صورة موجودة في Data"
        names = sorted(path.name for path in (root / "Data").iterdir() if path.is_file())
        assert names == ["holiday.jpg", "holiday_2.jpg"], names
        assert (root / "Data" / "holiday_2.jpg").read_bytes() == incoming_bytes
        assert library.row("holiday.jpg") is not None
        assert library.row("holiday_2.jpg") is not None
    finally:
        library.close()


def test_adding_a_photo_whose_generated_name_is_taken_keeps_the_existing_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root)
    try:
        first_source = make_image(tmp_path / "outside" / "one.jpg", (10, 20, 30))
        first = library.add_image(
            first_source, "أولى", datetime(2025, 3, 9, 14, 5, 0), date_source="name"
        )
        first_bytes = first.path.read_bytes()

        second_source = make_image(tmp_path / "outside" / "two.jpg", (200, 40, 40))
        second = library.add_image(
            second_source, "ثانية", datetime(2025, 3, 9, 14, 5, 0), date_source="name"
        )

        assert second.path != first.path
        assert first.path.read_bytes() == first_bytes, "كُتب فوق الصورة الأولى"
        assert second.path.read_bytes() == second_source.read_bytes()
    finally:
        library.close()


def test_the_export_never_overwrites_and_never_targets_the_original(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lib"
    source = make_image(root / "Data" / "IMG_0002.jpg", (30, 90, 160))
    library = Library(root=root, scan_now=True)
    try:
        entry = library.entries["IMG_0002.jpg"]
        original_bytes = source.read_bytes()

        first = library.export_entry(entry)
        first_bytes = first.read_bytes()
        second = library.export_entry(entry)

        assert first != source and second != source, "التصدير كتب فوق الأصل"
        assert second != first, "التصدير الثاني كتب فوق الأول"
        assert source.read_bytes() == original_bytes
        assert first.read_bytes() == first_bytes, "التصدير الثاني غيّر ملف الأول"
        assert sorted(path.name for path in first.parent.iterdir()) == [
            "IMG_0002-edited-2.jpg",
            "IMG_0002-edited.jpg",
        ]
    finally:
        library.close()
