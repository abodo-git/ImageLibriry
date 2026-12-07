"""اختبارات منطق المكتبة في core.py."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PIL import Image

from core import (
    Library,
    day_folder,
    default_name,
    format_date,
    parse_datetime_text,
    parse_timestamp,
)


def make_image(path: Path, size=(320, 200), color=(120, 160, 200)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


# ---------------------------------------------------------------------------
# تحليل التواريخ
# ---------------------------------------------------------------------------


def test_parse_timestamp_from_filename() -> None:
    assert parse_timestamp("2026-12-07_022624") == datetime(2026, 12, 7, 2, 26, 24)
    assert parse_timestamp("sunset_2024-05-12") == datetime(2024, 5, 12)
    assert parse_timestamp("IMG_2024-05-12 18-30-05_final") == datetime(
        2024, 5, 12, 18, 30, 5
    )
    assert parse_timestamp("no date here") is None
    assert parse_timestamp("2026-13-40_250000") is None


def test_parse_datetime_text() -> None:
    assert parse_datetime_text("2026-12-07 02:26:24") == datetime(
        2026, 12, 7, 2, 26, 24
    )
    assert parse_datetime_text("2026-12-07") == datetime(2026, 12, 7)
    assert parse_datetime_text("غير صالح") is None


def test_day_folder_and_formatting() -> None:
    date = datetime(2026, 12, 7, 2, 26, 24)
    assert day_folder(date) == "07-Dec-2026"
    assert format_date(date) == "2026-12-07 · 02:26"


def test_default_name_strips_timestamp() -> None:
    date = datetime(2026, 12, 7, 2, 26, 24)
    assert default_name(Path("sunset_2026-12-07_022624.jpg"), date) == "sunset"
    assert default_name(Path("2026-12-07_022624.jpg"), date) == "صورة 2026-12-07"


# ---------------------------------------------------------------------------
# المكتبة
# ---------------------------------------------------------------------------


def test_scan_registers_existing_images(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)

    entries = library.all_entries()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.name == "صورة 2026-12-07"
    assert entry.date == datetime(2026, 12, 7, 2, 26, 24)
    # تم حفظ البيانات الوصفية تلقائياً
    saved = json.loads((tmp_path / "library.json").read_text(encoding="utf-8"))
    assert "07-Dec-2026/2026-12-07_022624.jpg" in saved["items"]


def test_add_image_copies_into_data(tmp_path: Path) -> None:
    source = make_image(tmp_path / "outside" / "holiday.jpg")
    library = Library(root=tmp_path)

    entry = library.add_image(
        source, "رحلة", datetime(2025, 3, 9, 14, 5, 0)
    )

    assert entry.path.exists()
    assert entry.path.parent == tmp_path / "Data" / "09-Mar-2025"
    assert entry.path.name == "2025-03-09_140500.jpg"
    assert entry.name == "رحلة"
    # إضافة صورة أخرى بنفس الطابع الزمني لا تستبدل الأولى
    second = library.add_image(source, "رحلة 2", datetime(2025, 3, 9, 14, 5, 0))
    assert second.path != entry.path
    assert second.path.name == "2025-03-09_140500_2.jpg"


def test_make_thumbnail_and_search(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]

    thumb = library.make_thumbnail(entry, (0.25, 0.25, 0.75, 0.75))

    assert thumb.exists()
    assert entry.thumb_path == thumb
    with Image.open(thumb) as image:
        assert image.size == (160, 100)

    assert library.search("2026-12-07")
    assert library.search("صورة")
    assert library.search("لا يوجد") == []

    library.rename(entry, "قطة")
    assert library.search("قطة") == [entry]


def test_remove_keeps_or_deletes_file(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.make_thumbnail(entry, (0, 0, 1, 1))
    thumb = entry.thumb_path

    library.remove(entry, delete_file=False)
    assert entry.path.exists()
    assert not thumb.exists()
    assert library.entries == {}

    # إعادة الفحص تعيد تسجيل الصورة لأن ملفها ما زال موجوداً
    library.scan()
    assert len(library.entries) == 1

    entry = library.all_entries()[0]
    library.remove(entry, delete_file=True)
    assert not image.exists()


def test_categories_and_scoped_search(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    make_image(tmp_path / "Data" / "طبيعة" / "جبال" / "2026-11-01_090000.jpg")
    make_image(tmp_path / "Data" / "طبيعة" / "2026-11-02_090000.jpg")
    (tmp_path / "Data" / "فارغ").mkdir(parents=True)

    library = Library(root=tmp_path)
    categories = library.categories()
    assert "07-Dec-2026" in categories
    assert "طبيعة" in categories
    assert "طبيعة/جبال" in categories
    assert "فارغ" in categories  # المجلدات الفارغة تظهر أيضاً

    assert len(library.entries_in(None)) == 3
    assert len(library.entries_in("طبيعة")) == 2  # يشمل المجلدات الفرعية
    assert len(library.entries_in("طبيعة/جبال")) == 1
    assert len(library.search("2026-11", category="طبيعة")) == 2
    assert len(library.search("2026-11", category="07-Dec-2026")) == 0


def test_create_and_move_category(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.make_thumbnail(entry, (0, 0, 1, 1))
    old_thumb = entry.thumb_path
    assert old_thumb is not None

    category = library.create_category("طبيعة/جبال")
    assert (tmp_path / "Data" / "طبيعة" / "جبال").is_dir()

    moved = library.move_to_category(entry, category)
    assert moved.rel_path == "طبيعة/جبال/2026-12-07_022624.jpg"
    assert moved.path == (
        tmp_path / "Data" / "طبيعة" / "جبال" / "2026-12-07_022624.jpg"
    )
    assert moved.path.exists()
    assert moved.thumb_path is not None and moved.thumb_path.exists()
    assert not old_thumb.exists()
    assert "07-Dec-2026/2026-12-07_022624.jpg" not in library.entries

    reloaded = Library(root=tmp_path)
    entry2 = reloaded.entries["طبيعة/جبال/2026-12-07_022624.jpg"]
    assert entry2.thumb_path is not None and entry2.thumb_path.exists()


def test_create_category_rejects_bad_names(tmp_path: Path) -> None:
    library = Library(root=tmp_path)
    for bad in ("  ", "../خارج", "اسم:خطأ"):
        try:
            library.create_category(bad)
        except ValueError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"كان يجب رفض الاسم: {bad!r}")


def test_add_image_to_category(tmp_path: Path) -> None:
    source = make_image(tmp_path / "outside" / "holiday.jpg")
    library = Library(root=tmp_path)
    library.create_category("رحلات")

    entry = library.add_image(
        source, "بحر", datetime(2025, 3, 9, 14, 5), category="رحلات"
    )
    assert entry.path.parent == tmp_path / "Data" / "رحلات"
    assert entry.rel_path.startswith("رحلات/")


def test_link_hide_and_unlink_duplicates(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    make_image(
        tmp_path / "Data" / "طبيعة" / "2026-12-08_022624.jpg",
        color=(10, 20, 30),
    )
    make_image(
        tmp_path / "Data" / "طبيعة" / "2026-12-09_022624.jpg",
        color=(50, 60, 70),
    )
    library = Library(root=tmp_path)
    by_name = {entry.path.name: entry for entry in library.all_entries()}
    first = by_name["2026-12-07_022624.jpg"]
    second = by_name["2026-12-08_022624.jpg"]
    third = by_name["2026-12-09_022624.jpg"]

    group = library.link_duplicates([first.rel_path, second.rel_path])
    assert len(group) == 2
    assert library.duplicate_group_of(first.rel_path) == group

    # مع إخفاء المكرر تظهر صورة واحدة من المجموعة فقط
    visible = library.without_duplicates(library.all_entries())
    assert len(visible) == 2
    shown_from_group = [e for e in visible if e.rel_path in group]
    assert len(shown_from_group) == 1
    assert shown_from_group[0].rel_path == second.rel_path  # الأحدث أولاً

    # ضم صورة ثالثة إلى المجموعة
    merged = library.link_duplicates([third.rel_path, first.rel_path])
    assert sorted(merged) == sorted([first.rel_path, second.rel_path, third.rel_path])

    # فك ربط الثالثة
    library.unlink_duplicate(third.rel_path)
    assert library.duplicate_group_of(third.rel_path) is None
    assert library.duplicate_group_of(first.rel_path) == [first.rel_path, second.rel_path]

    # نقل صورة محدّثة المسار داخل المجموعة
    library.move_to_category(first, "أخرى")
    assert first.rel_path == "أخرى/2026-12-07_022624.jpg"
    assert first.rel_path in (library.duplicate_group_of(second.rel_path) or [])

    # الحفظ والتحميل
    reloaded = Library(root=tmp_path)
    assert reloaded.duplicate_group_of(second.rel_path) == [
        "أخرى/2026-12-07_022624.jpg",
        second.rel_path,
    ]

    # حذف عضو يترك الآخر بلا مجموعة
    library.remove(second)
    assert library.duplicate_group_of(first.rel_path) is None


def test_reload_persists_metadata(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.rename(entry, "اسم محفوظ")
    library.make_thumbnail(entry, (0, 0, 1, 0.5))

    reloaded = Library(root=tmp_path)
    entry2 = reloaded.all_entries()[0]
    assert entry2.name == "اسم محفوظ"
    assert entry2.thumb_path is not None and entry2.thumb_path.exists()
    assert entry2.crop == [0, 0, 320, 100]
