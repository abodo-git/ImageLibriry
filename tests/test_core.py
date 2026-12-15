"""اختبارات منطق المكتبة في core.py."""

from __future__ import annotations

import errno
import json
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

import core
from core import (
    Library,
    day_folder,
    default_name,
    format_date,
    parse_datetime_text,
    parse_timestamp,
)


@pytest.fixture(autouse=True)
def close_libraries(monkeypatch):
    """يغلق كل اتصال فتحه الاختبار حتى لا تبقى ملفات الفهرس مقفولة."""
    opened: list[Library] = []
    original_init = Library.__init__

    def tracked(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Library, "__init__", tracked)
    yield
    for library in opened:
        library.close()


def make_image(path: Path, size=(320, 200), color=(120, 160, 200)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def index_rows(root: Path) -> dict[str, sqlite3.Row]:
    conn = sqlite3.connect(root / "library.db")
    conn.row_factory = sqlite3.Row
    try:
        return {row["rel_path"]: row for row in conn.execute("SELECT * FROM items")}
    finally:
        conn.close()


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
    # البيانات الوصفية في الفهرس، وليس في library.json
    rows = index_rows(tmp_path)
    assert "07-Dec-2026/2026-12-07_022624.jpg" in rows
    assert rows["07-Dec-2026/2026-12-07_022624.jpg"]["status"] == "ok"
    assert not (tmp_path / "library.json").exists()


def test_add_image_copies_into_data(tmp_path: Path) -> None:
    source = make_image(tmp_path / "outside" / "holiday.jpg")
    library = Library(root=tmp_path)

    entry = library.add_image(
        source, "رحلة", datetime(2025, 3, 9, 14, 5, 0), date_source="name"
    )

    assert entry.path.exists()
    assert entry.path.parent == tmp_path / "Data" / "09-Mar-2025"
    assert entry.path.name == "2025-03-09_140500.jpg"
    assert entry.name == "رحلة"
    # إضافة صورة أخرى بنفس الطابع الزمني لا تستبدل الأولى
    second = library.add_image(
        source, "رحلة 2", datetime(2025, 3, 9, 14, 5, 0), date_source="name"
    )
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


def test_trash_takes_the_file_out_of_data_and_brings_it_back(tmp_path: Path) -> None:
    """المسار الذي يصل إليه المستخدم: ``trash`` ثم ``restore_from_trash``.

    وكان هنا فحص لـ``remove`` بحالتيه — إزالة تترك قبراً (``status='hidden'``)
    وحذف يمرّ بالسلة. قيس (15:51): لا ملف في البرنامج ينادي ``remove``، ولا
    حالة ``hidden`` تُنتَج من أي فعل للمستخدم، فحُذف المسار وحُذف فحصه. وما
    بقي هنا هو المسار الحقيقي، مقيساً بالبايتات لا بالاسم: الملف يخرج من Data
    ويعود إليها، والصفّ يقول ``trashed`` في الغضون.
    """
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.make_thumbnail(entry, (0, 0, 1, 1))
    thumb = entry.thumb_path

    library.trash(entry)
    assert not image.exists()
    # المصغرة تبقى: قائمة السلة تعرضها، والحذف النهائي هو الذي يزيلها (``purge``)
    assert thumb.exists()
    assert entry.status == "trashed"
    assert library.all_entries() == []
    assert [item.rel_path for item in library.trashed_entries()] == [entry.rel_path]

    restored = library.restore_from_trash(entry)
    assert restored.path.exists()
    assert restored.path == image
    assert [item.rel_path for item in library.all_entries()] == [restored.rel_path]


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

    assert len(library.search("", category=None)) == 3
    assert len(library.search("", category="طبيعة")) == 2  # يشمل المجلدات الفرعية
    assert len(library.search("", category="طبيعة/جبال")) == 1
    assert len(library.search("2026-11", category="طبيعة")) == 2
    assert len(library.search("2026-11", category="07-Dec-2026")) == 0

    counts = library.category_counts()
    assert counts.get("", 0) == 0
    assert counts["طبيعة"] == 2
    assert counts["طبيعة/جبال"] == 1
    assert counts["07-Dec-2026"] == 1
    assert counts.get("فارغ", 0) == 0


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
        source, "بحر", datetime(2025, 3, 9, 14, 5), category="رحلات",
        date_source="name",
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

    # مع إخفاء المكرر تظهر صورة واحدة من المجموعة فقط، والأحدث هي الظاهرة.
    # وكان هذا القياس عبر ``without_duplicates``؛ حُذفت الدالة (قرار 63) وصار
    # القياس على القاعدة التي تستعملها الشاشة فعلًا: ``dedupe_excluded``.
    hidden = set(library.dedupe_excluded())
    visible = [e for e in library.all_entries() if e.rel_path not in hidden]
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


# ---------------------------------------------------------------------------
# أمان البيانات: الحالتان اللتان كانتا تمحيان library.json
# ---------------------------------------------------------------------------


def test_missing_data_folder_keeps_all_metadata(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.rename(entry, "اسم ثمين")
    library.make_thumbnail(entry, (0.1, 0.1, 0.9, 0.9))
    other = make_image(
        tmp_path / "Data" / "07-Dec-2026" / "2026-12-08_022624.jpg",
        color=(9, 9, 9),
    )
    library.scan()
    library.link_duplicates(
        [entry.rel_path, "07-Dec-2026/2026-12-08_022624.jpg"]
    )
    library.close()

    # مجلد Data غير متاح في هذه الجلسة (مجلد مُعاد تسميته، قرص شبكة، OneDrive)
    (tmp_path / "Data").rename(tmp_path / "Data_offline")
    offline = Library(root=tmp_path)
    assert offline.data_available is False
    assert offline.count("ok") == 2  # لا حذف ولا تعليم كمفقود
    assert offline.entries[entry.rel_path].name == "اسم ثمين"
    assert offline.entries[entry.rel_path].status == "ok"
    assert offline.duplicate_groups == [[entry.rel_path, "07-Dec-2026/2026-12-08_022624.jpg"]]
    offline.close()

    # بعد إعادة المجلد: كل شيء كما كان
    (tmp_path / "Data_offline").rename(tmp_path / "Data")
    restored = Library(root=tmp_path)
    assert restored.data_available is True
    assert restored.entries[entry.rel_path].name == "اسم ثمين"
    assert restored.entries[entry.rel_path].crop == [32, 20, 288, 180]
    assert restored.entries[entry.rel_path].thumb_path is not None
    assert restored.entries[entry.rel_path].thumb_path.exists()
    assert len(restored.duplicate_groups) == 1
    assert other.exists()


def test_corrupt_library_json_is_set_aside(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    legacy = tmp_path / "library.json"
    legacy.write_text('{"items": {broken', encoding="utf-8")

    library = Library(root=tmp_path)

    assert not legacy.exists()
    set_aside = list(tmp_path.glob("library.json.corrupt-*"))
    assert len(set_aside) == 1
    assert set_aside[0].read_text(encoding="utf-8") == '{"items": {broken'
    assert library.notices  # يُبلَّغ المستخدم بدل الصمت
    # الصورة سُجّلت من القرص، ولم يُحذف الملف الأصلي
    assert len(library.all_entries()) == 1


def test_an_export_keeps_exif_and_marks_the_orientation_as_applied(
    tmp_path: Path,
) -> None:
    """البيانات تنتقل فعلاً، والاتجاه يُعلَن مطبّقاً: وسم خاطئ يميل الصورة مرتين."""
    path = tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[0x010F] = "MakerOfRecord"  # Make
    exif[0x0112] = 6  # الصورة مائلة ربع دورة في الملف
    Image.new("RGB", (40, 30), (5, 6, 7)).save(path, exif=exif)

    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        written = library.export_entry(entry)

        with Image.open(written) as exported:
            kept = exported.getexif()
        assert kept.get(0x010F) == "MakerOfRecord"
        assert kept.get(0x0112) == 1
    finally:
        library.close()


def test_an_export_that_cannot_read_exif_says_what_was_lost(
    tmp_path: Path, monkeypatch
) -> None:
    """الصورة تُصدَّر، وبياناتها لا: يُقال ذلك بدل "صُدّرت" وحدها."""
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    try:
        entries = library.all_entries()
        assert entries, "لم تُفهرس الصورة"
        monkeypatch.setattr(
            Library,
            "_export_exif",
            staticmethod(lambda image: (None, "بيانات EXIF في الصورة غير مقروءة")),
        )

        report = library.export_entries(entries)

        assert report.written == 1
        assert report.failed == 0
        assert report.exif_lost == 1
        assert "بيانات EXIF" in report.exif_note
        assert len(list(library.edited_dir.glob("*.jpg"))) == 1
    finally:
        library.close()


def test_an_export_format_that_drops_exif_is_named(tmp_path: Path, monkeypatch) -> None:
    """الصيغة التي ترفض البيانات: تُكتب الصورة، ويُقال إن البيانات لم تُنقل."""
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    original_save = Image.Image.save

    def refuse_exif(self, fp, fmt=None, **options):
        if "exif" in options:
            raise TypeError("encoder cannot take exif")
        return original_save(self, fp, fmt, **options)

    try:
        entries = library.all_entries()
        assert entries, "لم تُفهرس الصورة"
        monkeypatch.setattr(
            Library, "_export_exif", staticmethod(lambda image: (b"exif", ""))
        )
        monkeypatch.setattr(Image.Image, "save", refuse_exif)

        report = library.export_entries(entries)

        assert report.written == 1
        assert report.exif_lost == 1
        assert "لا تحمل بيانات EXIF" in report.exif_note
        assert len(list(library.edited_dir.glob("*.jpg"))) == 1
    finally:
        library.close()


def test_a_backup_that_cannot_be_written_is_not_claimed(
    tmp_path: Path, monkeypatch
) -> None:
    """الرسالة تقول ما جرى: نسخة احتياطية فشلت لا تُعلَن كأنها نجحت."""
    make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    legacy = {"version": 1, "items": {}, "duplicates": []}
    (tmp_path / "library.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
    )

    def full_disk(source, target):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "copy2", full_disk)

    library = Library(root=tmp_path)
    try:
        said = " ".join(library.notices)
        assert "ولم تُنسخ نسخة احتياطية" in said
        assert "القرص ممتلئ" in said
        assert "ونُسخت نسخة احتياطية" not in said
    finally:
        library.close()


def test_legacy_library_json_migrates_once(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    second = make_image(
        tmp_path / "Data" / "07-Dec-2026" / "2026-12-08_022624.jpg",
        color=(1, 2, 3),
    )
    thumb = tmp_path / "Thumbnails" / "07-Dec-2026" / "2026-12-07_022624.jpg"
    thumb.parent.mkdir(parents=True)
    Image.new("RGB", (60, 40), (5, 5, 5)).save(thumb)
    legacy = {
        "version": 1,
        "items": {
            "07-Dec-2026/2026-12-07_022624.jpg": {
                "name": "اسم من الملف القديم",
                "date": "2026-12-07 02:26:24",
                "thumb": "Thumbnails/07-Dec-2026/2026-12-07_022624.jpg",
                "crop": [10, 20, 30, 40],
            }
        },
        "duplicates": [
            ["07-Dec-2026/2026-12-07_022624.jpg", "07-Dec-2026/2026-12-08_022624.jpg"]
        ],
    }
    (tmp_path / "library.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
    )

    library = Library(root=tmp_path)

    entry = library.entries["07-Dec-2026/2026-12-07_022624.jpg"]
    assert entry.name == "اسم من الملف القديم"
    assert entry.crop == [10, 20, 30, 40]
    assert entry.thumb_path == thumb
    assert library.duplicate_groups == [
        ["07-Dec-2026/2026-12-07_022624.jpg", "07-Dec-2026/2026-12-08_022624.jpg"]
    ]
    # الملف القديم بقي كنسخة احتياطية وبقي كأثر، ولم يُقرأ مرة أخرى
    assert (tmp_path / "library.json.migrated").exists()
    assert list((tmp_path / "backups").glob("library-*.json"))
    assert image.exists() and second.exists()

    # جلسة ثانية: لا استيراد مكرر ولا تغيير على البيانات
    library.close()
    again = Library(root=tmp_path)
    assert again.entries["07-Dec-2026/2026-12-07_022624.jpg"].name == "اسم من الملف القديم"
    assert again.count() == 2


def test_scan_marks_missing_then_restores(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.rename(entry, "قطة")

    # نقل خارج المكتبة: الحذف يفشل على ويندوز إن كان الملف مفتوحاً
    gone = tmp_path / "gone" / image.name
    gone.parent.mkdir(parents=True, exist_ok=True)
    image.rename(gone)
    library.scan()

    assert library.all_entries() == []
    missing = [item for item in library.entries.values() if item.status == "missing"]
    assert [item.name for item in missing] == ["قطة"]
    assert library.count("missing") == 1

    make_image(image, color=(3, 3, 3))
    library.scan()

    assert [item for item in library.entries.values() if item.status == "missing"] == []
    assert [item.name for item in library.all_entries()] == ["قطة"]


def test_memory_matches_index_after_scan(tmp_path: Path) -> None:
    for day in ("07", "08", "09"):
        make_image(
            tmp_path / "Data" / "07-Dec-2026" / f"2026-12-{day}_022624.jpg",
            color=(int(day), 10, 20),
        )
    library = Library(root=tmp_path)
    library.scan()
    moved = tmp_path / "Data" / "07-Dec-2026" / "2026-12-09_022624.jpg"
    (tmp_path / "gone").mkdir(exist_ok=True)
    moved.rename(tmp_path / "gone" / moved.name)
    make_image(tmp_path / "Data" / "جديد" / "2026-12-10_022624.jpg")
    library.scan()

    rows = index_rows(tmp_path)
    assert set(rows) == set(library.entries)
    for rel_path, row in rows.items():
        entry = library.entries[rel_path]
        assert entry.status == row["status"]
        assert entry.name == row["name"]
        assert entry.size == row["size"]


def test_content_hash_is_recorded_and_stable(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    assert entry.content_hash == core.file_hash(image)

    library.close()
    again = Library(root=tmp_path)
    assert again.entries[entry.rel_path].content_hash == entry.content_hash


def test_thumbnails_of_same_stem_do_not_collide(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "x" / "photo.jpg")
    make_image(tmp_path / "Data" / "x" / "photo.png", color=(9, 9, 9))
    library = Library(root=tmp_path)
    by_name = {entry.path.name: entry for entry in library.all_entries()}

    jpg_thumb = library.make_thumbnail(by_name["photo.jpg"], (0, 0, 0.5, 0.5))
    png_thumb = library.make_thumbnail(by_name["photo.png"], (0.5, 0.5, 1, 1))

    assert jpg_thumb != png_thumb
    assert jpg_thumb.exists() and png_thumb.exists()
    assert by_name["photo.jpg"].thumb_path == jpg_thumb
    assert by_name["photo.png"].thumb_path == png_thumb


def test_adding_an_existing_image_keeps_its_name(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "07-Dec-2026" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.rename(entry, "قطة")

    found = library.entry_for_path(image)
    assert found is not None and found.rel_path == entry.rel_path
    assert found.name == "قطة"
    # ملف خارج Data ليس له سجل
    assert library.entry_for_path(tmp_path / "outside.jpg") is None


def test_move_rolls_back_when_index_write_fails(tmp_path: Path, monkeypatch) -> None:
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.make_thumbnail(entry, (0, 0, 1, 1))
    old_path = entry.path
    old_thumb = entry.thumb_path

    class FailingConnection:
        def __init__(self, real):
            self._real = real

        def execute(self, sql, *args):
            if sql.strip().startswith("UPDATE items"):
                raise sqlite3.OperationalError("simulated failure")
            return self._real.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._real, name)

        def __enter__(self):
            return self._real.__enter__()

        def __exit__(self, *exc_info):
            return self._real.__exit__(*exc_info)

    # الاتصال صار لكل خيط، فالاعتراض يقع على اتصال هذا الخيط
    real = library.conn
    monkeypatch.setattr(library._local, "conn", FailingConnection(real))
    with pytest.raises(sqlite3.OperationalError):
        library.move_to_category(entry, "b")
    monkeypatch.setattr(library._local, "conn", real)

    # الملف والمصغرة عادا إلى مكانهما، والفهرس ما زال يشير إلى المسار القديم
    assert old_path.exists()
    assert old_thumb is not None and old_thumb.exists()
    assert entry.rel_path == "a/2026-01-01_101010.jpg"
    assert not (tmp_path / "Data" / "b" / "2026-01-01_101010.jpg").exists()
    library.close()
    again = Library(root=tmp_path)
    assert again.entries["a/2026-01-01_101010.jpg"].name == entry.name


# ---------------------------------------------------------------------------
# الترقيم والتحميل الكسول
# ---------------------------------------------------------------------------


def test_index_is_not_fully_loaded_at_startup(tmp_path: Path) -> None:
    for day in range(1, 21):
        make_image(tmp_path / "Data" / "d" / f"2026-12-{day:02d}_010101.jpg")
    first = Library(root=tmp_path)
    first.close()

    # إقلاع عادي: لا يُبنى كائن لكل صورة
    library = Library(root=tmp_path, scan_now=False)
    assert dict.__len__(library.entries) == 0
    assert library.count() == 20
    # وأول طلب لصفحة يبني صفحة واحدة فقط
    page = library.query_page(0, 5)
    assert len(page) == 5
    assert dict.__len__(library.entries) == 0
    # وأي استخدام كامل (اختبارات، كود قديم) يحمّل الكل
    assert len(library.entries) == 20


def test_query_page_has_no_gaps_or_repeats(tmp_path: Path) -> None:
    for index in range(25):
        make_image(
            tmp_path / "Data" / "d" / f"2026-12-{(index % 28) + 1:02d}_{index:06d}.jpg",
            color=(index, 10, 20),
        )
    library = Library(root=tmp_path)
    everything = library.all_entries()
    assert library.count_matching() == 25

    seen: list[str] = []
    offset = 0
    while True:
        page = library.query_page(offset, 10)
        if not page:
            break
        seen.extend(entry.rel_path for entry in page)
        offset += len(page)

    assert seen == [entry.rel_path for entry in everything]
    assert len(set(seen)) == 25


def test_count_matching_respects_category_and_query(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "طبيعة" / "جبال" / "2026-11-01_090000.jpg")
    make_image(tmp_path / "Data" / "طبيعة" / "2026-11-02_090000.jpg")
    make_image(tmp_path / "Data" / "مدينة" / "2026-12-03_090000.jpg")
    library = Library(root=tmp_path)

    assert library.count_matching() == 3
    assert library.count_matching("طبيعة") == 2
    assert library.count_matching("طبيعة/جبال") == 1
    assert library.count_matching(query="2026-12") == 1
    assert library.count_matching("طبيعة", "2026-11") == 2
    assert library.count_matching(query="لا يوجد") == 0


def test_dedupe_filter_hides_all_but_the_newest(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-12-07_022624.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-12-08_022624.jpg", color=(1, 2, 3))
    make_image(tmp_path / "Data" / "d" / "2026-12-09_022624.jpg", color=(4, 5, 6))
    library = Library(root=tmp_path)
    paths = sorted(entry.rel_path for entry in library.all_entries())
    library.link_duplicates(paths)

    excluded = library.dedupe_excluded()
    assert sorted(excluded) == sorted(paths[:2])
    assert library.count_matching(exclude=excluded) == 1
    page = library.query_page(0, 10, exclude=excluded)
    assert [entry.rel_path for entry in page] == [paths[2]]


def test_the_dedupe_filter_reads_all_members_in_one_query(tmp_path: Path) -> None:
    """استعلام واحد للأعضاء كلهم: هذه قراءة تُنادى عند كل إعادة بناء للشاشة.

    تُقاس بعدد الاستعلامات لا بجملة: الخطأ بطء لا خبر خاطئ، فلا رسالة تكشفه.
    """
    for day in range(5):
        make_image(tmp_path / "Data" / "d" / f"2026-12-0{day + 1}_022624.jpg",
                   color=(day, day, day))
    library = Library(root=tmp_path)
    try:
        paths = sorted(entry.rel_path for entry in library.all_entries())
        library.link_duplicates(paths)

        statements: list[str] = []
        library.conn.set_trace_callback(statements.append)
        excluded = library.dedupe_excluded()
        library.conn.set_trace_callback(None)

        reads = [line for line in statements if "FROM items" in line]
        assert len(reads) == 1, f"استعلام لكل عضو: {len(reads)} استعلاماً لخمسة أعضاء"
        # والمعنى كما كان: كل عضو ليس الأحدث، والخمسة كلهم معروفون
        assert sorted(excluded) == paths[:4]
    finally:
        library.close()


def test_stored_date_wins_over_a_renamed_file(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "d" / "2026-12-07_022624.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    assert entry.date == datetime(2026, 12, 7, 2, 26, 24)

    # إعادة تسمية الملف بتاريخ آخر لا تغيّر التاريخ المحفوظ
    renamed = image.with_name("2025-01-02_030405.jpg")
    image.rename(renamed)
    library.scan()
    entry = library.entries["d/2025-01-02_030405.jpg"]
    assert entry.date == datetime(2026, 12, 7, 2, 26, 24)

    # وإعادة القراءة من الاسم إجراء صريح
    assert library.reread_date(entry) == datetime(2025, 1, 2, 3, 4, 5)
    assert entry.date == datetime(2025, 1, 2, 3, 4, 5)
    library.close()
    again = Library(root=tmp_path)
    assert again.entries["d/2025-01-02_030405.jpg"].date == datetime(2025, 1, 2, 3, 4, 5)


def test_root_images_show_as_their_own_category(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "2026-12-07_022624.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-12-08_022624.jpg", color=(1, 2, 3))
    library = Library(root=tmp_path)

    assert "" in library.categories()
    assert library.category_counts()[""] == 1
    assert [entry.rel_path for entry in library.search("", category="")] == [
        "2026-12-07_022624.jpg"
    ]


# ---------------------------------------------------------------------------
# المصغرات: تلقائية عند الإضافة، وبحجم بطاقة
# ---------------------------------------------------------------------------


def test_import_creates_a_thumbnail_and_a_card_without_cropping(tmp_path: Path) -> None:
    source = make_image(tmp_path / "outside" / "big.jpg", size=(1600, 1200))
    library = Library(root=tmp_path)
    entry = library.add_image(
        source, "صورة", datetime(2026, 1, 2, 3, 4, 5), date_source="name"
    )

    assert entry.thumb_path is None
    thumb = library.ensure_thumbnail(entry)
    assert thumb is not None and thumb.exists()
    assert entry.thumb_path == thumb
    card = entry.card_path
    assert card is not None and card.exists()
    assert card != thumb

    with Image.open(thumb) as image:
        assert max(image.size) <= 600
    with Image.open(card) as image:
        assert max(image.size) <= 320
    assert card.stat().st_size < thumb.stat().st_size


def test_a_new_crop_rewrites_the_card_thumbnail(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-01-02_030405.jpg", size=(900, 600))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.ensure_thumbnail(entry)
    card = entry.card_path
    assert card is not None
    before = card.stat().st_mtime_ns

    library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

    after = entry.card_path
    assert after is not None and after.stat().st_mtime_ns != before
    with Image.open(entry.thumb_path) as thumb, Image.open(after) as small:
        assert thumb.size[0] < thumb.size[1]  # القص الرأسي محفوظ
        assert max(small.size) <= 320


def test_fill_missing_thumbs_works_through_the_backlog(tmp_path: Path) -> None:
    for index in range(5):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-0{index + 1}_030405.jpg",
            size=(800, 600),
            color=(index * 20, 30, 40),
        )
    library = Library(root=tmp_path)
    assert library.summary_counts()["pending"] == 5

    assert library.fill_missing_thumbs(3) == 3
    assert library.summary_counts()["pending"] == 2
    assert library.fill_missing_thumbs(10) == 2
    assert library.summary_counts()["pending"] == 0
    assert all(entry.card_path is not None for entry in library.all_entries())


def test_same_stem_images_get_different_card_files(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "x" / "photo.jpg", size=(800, 600))
    make_image(tmp_path / "Data" / "x" / "photo.png", size=(800, 600), color=(1, 2, 3))
    library = Library(root=tmp_path)
    for entry in library.all_entries():
        library.ensure_thumbnail(entry)
    cards = {str(entry.card_path) for entry in library.all_entries()}
    assert len(cards) == 2


def test_a_card_is_rebuilt_from_the_thumbnail_with_the_original_unreadable(
    tmp_path: Path, monkeypatch
) -> None:
    """البطاقة تُعاد من المصغرة، ولا يُفتح الأصل لها.

    الفشل يُوقَع صراحةً بدل انتظاره من صلاحيات القرص: chmod على ويندوز لا
    يمنع المالك من القراءة، فكان الاختبار القديم يمرّ هناك دون أن يمشي على
    المسار الذي سُمّي له. وكان يمرّ على كل نظام لسبب آخر: بطاقة قائمة تعيده
    من أول شرط في ``ensure_thumbnail`` قبل أن يُقرأ أي ملف.
    """
    make_image(tmp_path / "Data" / "d" / "2026-01-02_030405.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.ensure_thumbnail(entry)
    thumb = entry.thumb_path
    assert thumb is not None and thumb.exists()
    assert entry.card_thumb is not None and entry.card_thumb.exists()
    # البطاقة غابت وحدها: تُعاد من المصغرة، ولا حاجة للأصل.
    entry.card_thumb.unlink()

    opened: list[Path] = []
    real_open = core.open_photo

    def refuse_the_original(path, *args, **kwargs):
        opened.append(Path(path))
        if Path(path) == entry.path:
            raise PermissionError(errno.EACCES, "الأصل غير قابل للقراءة")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(core, "open_photo", refuse_the_original)

    assert library.ensure_thumbnail(entry) == thumb
    assert entry.card_thumb is not None and entry.card_thumb.exists(), (
        "لم تُبنَ البطاقة من المصغرة"
    )
    assert entry.path not in opened, "فُتح الأصل لبناء البطاقة"


def test_the_unreadable_original_stops_a_build_that_needs_it(
    tmp_path: Path, monkeypatch
) -> None:
    """الضبط السالب: الوقع نفسه يصل حين يحتاج البناء الأصل فعلاً.

    بدونه لا يُثبت الاختبار الأول شيئاً: «لم يُفتح الأصل» تصدق أيضاً لو كان
    الوقع لا يصل إلى الأصل أصلاً.
    """
    make_image(tmp_path / "Data" / "d" / "2026-01-03_030405.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.ensure_thumbnail(entry)
    assert entry.thumb_path is not None
    entry.thumb_path.unlink()
    entry.thumb_path = None

    opened: list[Path] = []
    real_open = core.open_photo

    def refuse_the_original(path, *args, **kwargs):
        opened.append(Path(path))
        if Path(path) == entry.path:
            raise PermissionError(errno.EACCES, "الأصل غير قابل للقراءة")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(core, "open_photo", refuse_the_original)

    with pytest.raises(PermissionError):
        library.ensure_thumbnail(entry)
    assert entry.path in opened, "لم يُفتح الأصل أصلاً، فالوقع لا يقيس شيئاً"


# ---------------------------------------------------------------------------
# السلة والاسترجاع، وقفل النسخة الواحدة
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.name == "nt",
    reason="chmod لا يمنع القراءة على ويندوز، فالاختبار لا يقيس شيئاً هناك",
)
def test_trash_keeps_metadata_and_restores_it(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "d" / "2026-01-02_030405.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.rename(entry, "اسم محفوظ")
    library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

    trashed = library.trash(entry)
    assert trashed.exists() and not image.exists()
    assert entry.status == "trashed"
    assert library.count() == 0

    library.close()
    again = Library(root=tmp_path)
    trashed_entry = again.trashed_entries()[0]
    assert trashed_entry.name == "اسم محفوظ"
    restored = again.restore_from_trash(trashed_entry)
    assert restored.path.exists() and restored.status == "ok"
    assert restored.name == "اسم محفوظ"
    assert restored.crop == [0, 0, 400, 600]


def test_purge_removes_the_file_for_good(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "d" / "2026-01-02_030405.jpg", size=(400, 300))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.ensure_thumbnail(entry)
    thumb, card = entry.thumb_path, entry.card_path
    library.trash(entry)
    trashed_path = library.trashed_entries()[0]

    library.purge(trashed_path)

    assert library.trashed_entries() == []
    assert library.row(entry.rel_path) is None
    assert not image.exists()
    assert thumb is not None and not thumb.exists()
    assert card is not None and not card.exists()


def test_empty_trash_clears_everything(tmp_path: Path) -> None:
    for index in range(3):
        make_image(tmp_path / "Data" / "d" / f"2026-01-0{index + 1}_030405.jpg")
    library = Library(root=tmp_path)
    for entry in library.all_entries():
        library.trash(entry)
    assert len(library.trashed_entries()) == 3
    assert library.empty_trash().deleted == 3
    assert library.trashed_entries() == []
    assert library.count("trashed") == 0


def test_single_instance_lock_refuses_a_second_window(tmp_path: Path) -> None:
    from core import SingleInstance

    first = SingleInstance(tmp_path / ".imagelib.lock")
    second = SingleInstance(tmp_path / ".imagelib.lock")
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_export_writes_the_adjusted_image_at_full_resolution(tmp_path: Path) -> None:
    path = make_image(tmp_path / "Data" / "d" / "2026-11-02_090000.jpg", size=(900, 600))
    before = path.read_bytes()
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]

    library.set_angle(entry, 6.0)
    library.make_thumbnail(entry, (0.25, 0.25, 0.75, 0.75))

    target = library.export_entry(entry)

    assert target != path
    # النسخة المصدَّرة تُكتب في Edited بجوار Data، فلا تصير صورة جديدة في المكتبة
    assert target.parent == tmp_path / "Edited"
    assert target.parent.is_dir()
    assert target.name == "2026-11-02_090000-edited.jpg"
    assert path.read_bytes() == before  # الأصل لا يُكتب
    with Image.open(target) as exported:
        # القص المحفوظ بالبكسل في فضاء الصورة بعد الدوران والتسوية
        width, height = exported.size
        assert exported.format == "JPEG"
        assert abs(width / height - 450 / 300) < 0.02
        assert width <= 450 and height <= 300

    # تصدير ثانٍ لا يستبدل الأول
    second = library.export_entry(entry)
    assert second.name == "2026-11-02_090000-edited-2.jpg"
    assert target.exists() and second.exists()


def test_export_to_a_chosen_folder_keeps_the_format(tmp_path: Path) -> None:
    path = make_image(tmp_path / "Data" / "d" / "2026-11-03_090000.png", size=(400, 300))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    out = tmp_path / "تصدير"
    out.mkdir()

    target = library.export_entry(entry, out)

    assert target.parent == out
    assert target.suffix == ".png"
    with Image.open(target) as exported:
        assert exported.size == (400, 300)
        assert exported.format == "PNG"
    assert path.exists()


def test_straightened_export_has_no_black_corners(tmp_path: Path) -> None:
    path = make_image(
        tmp_path / "Data" / "d" / "2026-11-05_090000.jpg", size=(900, 600), color=(200, 40, 40)
    )
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.set_angle(entry, 6.0)

    target = library.export_entry(entry)

    with Image.open(target) as exported:
        width, height = exported.size
        corners = [
            exported.getpixel((0, 0)),
            exported.getpixel((width - 1, 0)),
            exported.getpixel((0, height - 1)),
            exported.getpixel((width - 1, height - 1)),
        ]
    # لو بقيت مثلثات الدوران لكانت الزوايا سوداء
    assert all(pixel[0] > 150 and pixel[1] < 100 for pixel in corners), corners
    assert width < 900 and height < 600
    assert abs(width / height - 900 / 600) < 0.02
    assert path.exists()


def test_scan_ignores_exports_and_exported_names(tmp_path: Path) -> None:
    path = make_image(tmp_path / "Data" / "d" / "2026-11-06_090000.jpg", size=(400, 300))
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    exported = library.export_entry(entry)

    # تصدير عادي: المجلد خارج Data فلا يظهر كصورة جديدة
    assert exported.parent == tmp_path / "Edited"
    assert library.scan() == 0
    assert library.count() == 1

    # حارس: نسخة وضعها المستخدم في Data بيده لا تُفهرس
    hand = path.with_name("2026-11-06_090000-edited.jpg")
    hand.write_bytes(path.read_bytes())
    other = path.with_name("2026-11-06_100000.jpg")
    other.write_bytes(path.read_bytes())
    assert library.scan() == 1
    assert library.count() == 2
    assert library.entry_for_path(hand) is None


# ---------------------------------------------------------------------------
# مجلد المكتبة المحفوظ في إعدادات المستخدم
# ---------------------------------------------------------------------------


def test_the_chosen_library_folder_survives_a_restart(tmp_path: Path) -> None:
    """الإعداد يُكتب خارج المكتبة ويُقرأ كما هو عند التشغيل التالي."""
    target = tmp_path / "libs" / "pics"
    saved = core.save_library_root(target, path=tmp_path / "cfg" / "settings.json")
    assert saved.is_file()
    assert core.load_library_root(tmp_path / "default", path=saved) == target


def test_a_corrupt_settings_file_falls_back_to_the_default(tmp_path: Path) -> None:
    """إعداد تالف لا يمنع الإقلاع: يعود البرنامج إلى المجلد الافتراضي."""
    file = tmp_path / "settings.json"
    file.write_text("{ليس JSON", encoding="utf-8")
    assert core.load_library_root(tmp_path / "default", path=file) == tmp_path / "default"
    missing = tmp_path / "nope.json"
    assert core.load_library_root(tmp_path / "default", path=missing) == tmp_path / "default"


def test_resolve_library_root_takes_a_library_a_data_folder_or_a_new_one(
    tmp_path: Path,
) -> None:
    """ثلاث حالات حقيقية: مكتبة قائمة، مجلد Data نفسه، أو مجلد جديد."""
    existing = tmp_path / "existing"
    (existing / "Data").mkdir(parents=True)
    assert core.resolve_library_root(existing) == existing

    index_only = tmp_path / "indexed"
    index_only.mkdir()
    (index_only / "library.db").write_bytes(b"")
    assert core.resolve_library_root(index_only) == index_only

    data = tmp_path / "plain" / "Data"
    data.mkdir(parents=True)
    assert core.resolve_library_root(data) == tmp_path / "plain"

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert core.resolve_library_root(fresh) == fresh


def test_the_preview_is_a_capped_jpeg_and_old_pngs_are_cleaned(tmp_path: Path) -> None:
    """المعاينة صورة شاشة: JPEG بحد 1600، ونسخة PNG القديمة تُمسح معها."""
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    Image.new("RGB", (3000, 2000), (40, 80, 120)).save(folder / "صورة.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]

    preview = library.preview_path(entry)
    assert preview.suffix == ".jpg"
    with Image.open(preview) as image:
        assert max(image.size) == 1600

    # ملف PNG من النسخة القديمة: يُمسح عند كتابة المعاينة الجديدة
    legacy = library.preview_dir / f"{preview.name.split('-')[0]}-legacy.png"
    legacy.write_bytes(b"old")
    preview.unlink()
    library.preview_path(entry)
    assert not legacy.exists()
    library.close()


def test_clearing_the_preview_cache_frees_space_and_spares_the_photos(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    Image.new("RGB", (1200, 800), (10, 90, 40)).save(folder / "صورة.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.preview_path(entry)

    count, size = library.preview_stats()
    assert count == 1 and size > 0
    cleared = library.clear_previews()
    assert (cleared.deleted, cleared.freed) == (count, size)
    assert library.preview_stats() == (0, 0)
    assert entry.path.exists()  # الأصل لم يُمسّ
    # ويُعاد بناؤها عند الطلب
    assert library.preview_path(entry).exists()
    library.close()


def test_a_rescan_reads_the_content_the_stat_cannot_see(tmp_path: Path) -> None:
    """ملف تغيّر محتواه وبقي حجمه وطابعه: الفحص العادي لا يراه، وإعادة القراءة تراه.

    الحجم والطابع الزمني قياس رخيص يكذب حين تُنسخ صورة فوق أخرى داخل نبضة
    ساعة واحدة، وهو ما يحدث على ويندوز. هذا هو المخرج اليدوي منه.
    """
    import os

    path = tmp_path / "Data" / "d" / "2026-08-05_101010.bmp"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), (200, 20, 20)).save(path)
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None and thumb.exists()
        before_hash = entry.content_hash
        before_size = path.stat().st_size
        before_mtime = path.stat().st_mtime

        Image.new("RGB", (64, 64), (20, 20, 200)).save(path)
        assert path.stat().st_size == before_size
        os.utime(path, (before_mtime, before_mtime))

        # التحديث العادي: لا جديد، والبصمة كما هي، والصورة في الحقيقة أخرى
        assert library.scan() == 0
        assert entry.content_hash == before_hash

        report = library.rescan_from_disk()
        assert report.changed == 1
        assert report.invalidated == 1
        # السجل المقروء من الفهرس الآن هو ما يراه التطبيق بعد إعادة القراءة
        fresh = library.all_entries()[0]
        assert fresh.content_hash is not None
        assert fresh.content_hash != before_hash
        # المصغرة القديمة كانت تصف صورة أخرى: أُسقطت لتُبنى من الجديد
        assert fresh.thumb_path is None
        assert not thumb.exists()
    finally:
        library.close()


def test_a_photo_hidden_by_an_older_build_comes_back_on_scan(tmp_path: Path) -> None:
    """صفٌّ ``hidden`` من بناء أقدم يعود إلى المكتبة، لا يبقى بلا باب.

    الإخفاء كان باباً في أول بناء (نموذج الإزالة بخيار «احتفظ بالملف»)، وحُذف
    الباب في القرار 60 مع ``restore``. فصفٌّ مخفي عند مستخدم قديم ملفه ما زال
    في Data كان سيبقى خارج ``all_entries`` إلى الأبد. قيس هنا: الفحص يعيده
    ``ok``، ويظهر في المكتبة، وملفه لم يُمَس.
    """
    image = make_image(tmp_path / "Data" / "d" / "p.jpg")
    library = Library(root=tmp_path)
    entry = library.all_entries()[0]
    library.conn.execute(
        "UPDATE items SET status = 'hidden' WHERE rel_path = ?", (entry.rel_path,)
    )
    library.conn.commit()
    assert library.all_entries() == []

    library.scan()

    assert [found.rel_path for found in library.all_entries()] == [entry.rel_path]
    assert library.row(entry.rel_path)["status"] == "ok"
    assert image.exists()
