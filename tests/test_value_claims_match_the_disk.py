"""كل رقم يعرضه التطبيق يُقاس على القرص، لا على المتغيّر الذي أنتجه.

الرقم الخاطئ في رسالة أخطر من الرسالة الخاطئة عن فعل: المستخدم يتحقق من
الفعل، ويصدّق الرقم. هذا الملف يأخذ أرقام الشاشة — أعداد الشريط الجانبي،
و«تغيّر محتوى N»، و«لم يتغيّر منها شيء»، وعدد قيد التجهيز، والبايتات
المتحررة، وعدد مجموعات التكرار، وعدد نتائج البحث — ويقارنها بما على القرص
أو بما يُحسب بطريق مستقل عن الطريق الذي أنتج الرقم.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library, format_date_ltr, photo_count
from ui import bulk as bulk_module


def make_png(path: Path, color=(20, 40, 60), size=(64, 40)) -> Path:
    """PNG لأن حجمه لا يتغيّر بتغيّر اللون: يسمح بتغيير محتوى بلا تغيير حجم."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, "PNG")
    return path


def files_under(directory: Path, suffix: str = "*.png") -> list[Path]:
    if not directory.is_dir():
        return []
    return [path for path in directory.rglob(suffix) if path.is_file()]


def test_the_sidebar_counts_are_the_files_on_disk(tmp_path: Path) -> None:
    """«الكل 2» و«المفقودة 1» و«السلة 1»: أعداد ملفات، لا أعداد صفوف."""
    for index in range(4):
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (index * 50, 20, 30))
    library = Library(root=tmp_path)
    try:
        entries = library.all_entries()
        library.trash(entries[0])
        # نقل خارج المكتبة بدل حذف: يعمل على ويندوز أيضاً
        gone = tmp_path / "gone" / entries[1].path.name
        gone.parent.mkdir(parents=True, exist_ok=True)
        entries[1].path.rename(gone)
        library.rescan_from_disk()

        counts = library.summary_counts()
        assert counts["ok"] == len(files_under(library.data_dir)) == 2
        assert counts["missing"] == 1
        assert (
            library.count("trashed") == len(files_under(library.trash_dir)) == 1
        )
    finally:
        library.close()


def test_the_changed_count_is_the_number_of_files_that_changed(
    tmp_path: Path,
) -> None:
    """«تغيّر محتوى صورتين»: صورتان تغيّرتا فعلاً، والحجم والطابع كما هما."""
    paths = [
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (10 * index, 40, 90))
        for index in range(3)
    ]
    originals = [path.read_bytes() for path in paths]
    library = Library(root=tmp_path)
    try:
        for path in paths[:2]:
            stat = path.stat()
            Image.new("RGB", (64, 40), (250, 10, 10)).save(path, "PNG")
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

        # الحقيقة تُحسب من الملفات نفسها، لا من عدّاد المكتبة
        expected = sum(
            1 for path, before in zip(paths, originals, strict=True) if path.read_bytes() != before
        )
        assert expected == 2

        report = library.rescan_from_disk()

        assert report.checked == 3
        assert report.changed == expected, "العدد لا يطابق ما تغيّر على القرص"
        assert report.invalidated == expected
    finally:
        library.close()


def test_nothing_changed_is_a_promise_about_every_file(tmp_path: Path) -> None:
    """«لم يتغيّر منها شيء» بعد قراءة كل صورة: الرقم هو عدد الملفات."""
    for index in range(3):
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (10 * index, 40, 90))
    library = Library(root=tmp_path)
    try:
        report = library.rescan_from_disk()
        assert report.changed == 0
        assert report.added == 0
        assert report.checked == len(files_under(library.data_dir)) == 3
    finally:
        library.close()


def test_the_pending_count_is_the_photos_without_a_thumb_on_disk(
    tmp_path: Path,
) -> None:
    """«قيد التجهيز 3»: ثلاث صور بلا ملف مصغرة، ثم صفر وثلاثة ملفات."""
    for index in range(3):
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (10 * index, 40, 90))
    library = Library(root=tmp_path)
    try:
        assert library.summary_counts()["pending"] == 3
        assert files_under(library.thumbs_dir, "*.jpg") == []

        for entry in library.all_entries():
            library.ensure_thumbnail(entry)

        assert library.summary_counts()["pending"] == 0
        for entry in library.all_entries():
            assert library.thumbnail_path_for(entry.rel_path).exists(), (
                f"قيل إن لا شيء ينتظر والمصغرة غائبة: {entry.rel_path}"
            )
    finally:
        library.close()


def test_the_freed_size_is_the_bytes_that_left_the_disk(tmp_path: Path) -> None:
    """«تحرّر 1.2 ميجابايت»: مجموع أحجام الملفات التي حُذفت فعلاً."""
    for index in range(2):
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (10 * index, 40, 90))
    library = Library(root=tmp_path)
    try:
        for entry in library.all_entries():
            library.preview_path(entry)

        before = files_under(library.preview_dir, "*.jpg")
        measured = sum(path.stat().st_size for path in before)
        cleared = library.clear_previews()
        count, freed = cleared.deleted, cleared.freed

        assert count == len(before) >= 2
        assert freed == measured, "الحجم المعلن ليس مجموع ما حُذف"
        assert files_under(library.preview_dir, "*.jpg") == []
    finally:
        library.close()


def test_the_duplicate_count_is_groups_with_two_files_present(
    tmp_path: Path,
) -> None:
    """«التكرارات 2»: مجموعتان ما زال في كل منهما ملفان على القرص."""
    root = tmp_path
    for name in ("a1", "a2", "b1", "b2"):
        make_png(root / "Data" / "d" / f"{name}.png", (30, 60, 90))
    library = Library(root=root)
    try:
        library.link_duplicates(["d/a1.png", "d/a2.png"])
        library.link_duplicates(["d/b1.png", "d/b2.png"])
        assert len(library.duplicate_groups_live()) == 2

        gone = tmp_path / "gone" / "b2.png"
        gone.parent.mkdir(parents=True, exist_ok=True)
        (root / "Data" / "d" / "b2.png").rename(gone)
        library.rescan_from_disk()

        assert len(library.duplicate_groups_live()) == 1, (
            "مجموعة اختفى أحد ملفيها ما زالت تُعدّ مجموعة حيّة"
        )
    finally:
        library.close()


def test_the_search_total_is_the_matches_among_the_photos(tmp_path: Path) -> None:
    """«نتيجتان في «الكل»»: صورتان اسمهما يحمل الكلمة، محسوبتين بطريق آخر."""
    for index in range(5):
        make_png(tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.png", (10 * index, 40, 90))
    library = Library(root=tmp_path)
    try:
        entries = library.all_entries()
        library.rename(entries[0], "طريق البحر")
        library.rename(entries[1], "طريق الجبل")

        page, total = library.page_with_total(0, 100, None, "طريق", [])

        expected = [entry for entry in library.all_entries() if "طريق" in entry.name]
        assert len(expected) == 2
        assert total == len(page) == len(expected)
    finally:
        library.close()

def test_the_date_shown_is_the_stored_one_not_the_name_or_the_clock(
    tmp_path: Path,
) -> None:
    """التاريخ المعروض هو المحفوظ: تغيير طابع الملف أو اسمه لا يغيّره."""
    path = make_png(tmp_path / "Data" / "d" / "2026-05-01_101010.png")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        stored = datetime(2026, 5, 1, 10, 10, 10)
        assert entry.date == stored
        shown = format_date_ltr(entry.date, entry.time_known)
        assert shown == format_date_ltr(stored, True)

        # طابع زمني أحدث بكثير: التاريخ المحفوظ هو المرجع لا ساعة الملف
        os.utime(path, (1893456000, 1893456000))  # 2030
        library.scan()
        assert library.all_entries()[0].date == stored

        # اسم يقول تاريخاً آخر: البصمة تعرّف الصورة، فالبيانات تبقى معها
        renamed = path.with_name("2030-01-01_090000.png")
        path.rename(renamed)
        library.scan()
        entry = library.entry_for_path(renamed)
        assert entry is not None, "الصورة لم تُتبنَّ بعد إعادة التسمية"
        assert entry.date == stored, "اسم الملف غلب التاريخ المحفوظ"
    finally:
        library.close()


def test_a_date_only_name_does_not_invent_a_time(tmp_path: Path) -> None:
    """اسم بتاريخ بلا ساعة: «بلا وقت معروف»، لا منتصف ليل مُختلق."""
    path = tmp_path / "Data" / "d" / "2026-05-01.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 40), (20, 40, 60)).save(path, "PNG")
    stamp = datetime(2026, 5, 1, 14, 30, 0).timestamp()
    os.utime(path, (stamp, stamp))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        assert entry.date.date() == datetime(2026, 5, 1).date()
        assert entry.time_known is False, "اسم بلا ساعة لا يخترع ساعة"
        assert format_date_ltr(entry.date, entry.time_known) == format_date_ltr(
            entry.date, False
        )
    finally:
        library.close()


def test_the_skipped_count_is_the_photos_already_there(tmp_path: Path) -> None:
    """«تُخطّيت 5 موجودة بالفعل»: خمسة ملفات في Data، لا عشرة."""
    (tmp_path / "lib").mkdir()
    library = Library(root=(tmp_path / "lib"), scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(5):
        make_png(source / f"{index + 1}.png", (index * 30, 20, 30))
    try:
        first = library.import_folder(source)
        second = library.import_folder(source)

        assert first.added == 5
        assert second.added == 0
        assert second.skipped == 5
        assert len(files_under(library.data_dir)) == 5, "نسخ مكررة في Data"
        summary = bulk_module.BulkImportScreen._import_summary(second)
        assert f"تُخطّيت {photo_count(5)}" in summary
        assert "موجودة بالفعل" in summary
    finally:
        library.close()
