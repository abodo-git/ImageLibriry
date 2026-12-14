"""كل رسالة تقول «تم» يقابلها اختبار يتحقق من الأثر على القرص.

العدّاد يتبع الفهرس، والفهرس يتبع الكود: صف يُقلَب بلا نقل ملف يجعل كل
الاختبارات خضراء والرسالة كاذبة. هذا الملف ينظر إلى الملفات نفسها: أين صار
الملف، وهل بقي مكانه القديم، وهل اختفى فعلاً حين قيل «حُذف نهائياً».

الجدول أدناه يربط كل فعل يطمئن المستخدم باسم اختباره هنا، وفي آخر الملف
اختباران يمنعان الجدول من أن يصير زينة: الفعل يجب أن يبقى موجوداً في رسائل
التطبيق، والاختبار المذكور يجب أن يبقى موجوداً في هذا الملف.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def make_image(path: Path, color=(20, 40, 60), size=(60, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def one_photo(tmp_path: Path) -> tuple[Library, Path]:
    path = make_image(tmp_path / "lib" / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path / "lib")
    return library, path


# -- ما يقول التطبيق إنه كتبه ------------------------------------------------


def test_an_added_photo_is_on_disk_inside_the_library(tmp_path: Path) -> None:
    """«تمت إضافة الصورة»: النسخة موجودة في Data، والأصل لم يُمسّ."""
    (tmp_path / "lib").mkdir()
    library = Library(root=tmp_path / "lib", scan_now=False)
    source = make_image(tmp_path / "خارج" / "new.jpg")
    try:
        entry = library.add_image(
            source, "صورة", datetime(2026, 12, 7, 9, 0, 0), date_source="name"
        )
        assert entry.path.exists()
        assert library.data_dir in entry.path.parents
        assert entry.path.read_bytes() == source.read_bytes()
        assert source.exists(), "الأصل نُقل بدل أن يُنسخ"
    finally:
        library.close()


def test_an_imported_folder_really_copies_every_photo(tmp_path: Path) -> None:
    """«أُضيفت 3 صور»: ثلاثة ملفات في Data، لا ثلاثة صفوف."""
    (tmp_path / "lib").mkdir()
    library = Library(root=tmp_path / "lib", scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(3):
        make_image(source / f"2026-05-0{index + 1}_101010.jpg", (index * 30, 20, 30))
    try:
        report = library.import_folder(source)
        assert report.added == 3
        copied = [path for path in library.data_dir.rglob("*.jpg")]
        assert len(copied) == 3
        assert all(path.stat().st_size > 0 for path in copied)
    finally:
        library.close()


def test_a_renamed_photo_keeps_its_file_and_changes_its_name(tmp_path: Path) -> None:
    """«سُمّيت الصورة»: الاسم في الفهرس، والملف نفسه لم يُحرَّك."""
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        before = path.read_bytes()
        library.rename(entry, "اسم جديد")
        assert library.row(entry.rel_path)["name"] == "اسم جديد"
        assert path.exists(), "إعادة التسمية حرّكت الملف بلا داعٍ"
        assert path.read_bytes() == before
    finally:
        library.close()


def test_moving_to_a_category_moves_the_file_itself(tmp_path: Path) -> None:
    """«نُقلت الصورة إلى «تصنيف»»: الملف هناك، وليس في مكانه القديم."""
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        before = path.read_bytes()
        moved = library.move_to_category(entry, "رحلات")
        assert moved.path.exists()
        assert moved.path.parent == library.data_dir / "رحلات"
        assert not path.exists(), "بقي الملف في مكانه القديم"
        assert moved.path.read_bytes() == before
    finally:
        library.close()


# -- ما يقول التطبيق إنه نقله أو حذفه ----------------------------------------


def test_trashing_a_photo_moves_the_file_into_the_program_trash(
    tmp_path: Path,
) -> None:
    """«نُقلت «الصورة» إلى السلة»: الملف في مجلد السلة، لا صف تغيّر حاله."""
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        trashed = library.trash(entry)
        assert trashed.exists()
        assert library.trash_dir in trashed.parents
        assert not path.exists(), "الصف تغيّر والملف بقي في مكانه"
        assert trashed.read_bytes()
    finally:
        library.close()


def test_restoring_puts_the_file_back_where_it_was(tmp_path: Path) -> None:
    """«استُعيدت صورة»: الملف عاد إلى مساره الأصلي، لا إلى صف مفتوح."""
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        original = path.read_bytes()
        trashed = library.trash(entry)
        restored = library.restore_from_trash(library.trashed_entries()[0])

        assert restored.path == path
        assert path.exists(), "قيل «استُعيدت» والملف ما زال في السلة"
        assert path.read_bytes() == original
        assert not trashed.exists()
    finally:
        library.close()


def test_purging_one_photo_removes_the_file_from_disk(tmp_path: Path) -> None:
    """«حُذفت «الصورة» نهائياً»: لا ملف في السلة ولا في Data."""
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        trashed = library.trash(entry)
        library.purge(library.trashed_entries()[0])

        assert not trashed.exists(), "قيل «نهائياً» والملف ما زال في السلة"
        assert not path.exists()
        assert library.trashed_entries() == []
    finally:
        library.close()


def test_a_file_at_a_trashed_photo_path_is_not_absorbed_into_its_record(
    tmp_path: Path,
) -> None:
    """ملف ظهر في مسار صورة في السلة ليس ملفها: لا يُكتب على سجلها.

    كان الفحص يقرأ الملف الجديد ويضع بصمته وحجمه على سجل الصورة التي في السلة،
    ويُسقط مصغرتها، ويترك الصورة الجديدة غير مرئية بلا كلمة. فسجل السلة صار
    يصف صورة أخرى، والاستعادة بعده تُعيد صورة ببصمة ليست لها.

    وبعد أن صار مفتاح الصفّ في السلة هو مسارها في السلة، صار المسار في Data
    حرّاً: الملف الجديد يُضاف صورةً جديدة، وسجل السلة يبقى كما هو. فالفحص لا
    يحتاج أن يحجب شيئاً ولا أن يقول إن المسار محجوز.
    """
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        before = library.row(entry.rel_path)
        assert before is not None and before["thumb"] is not None
        original_rel = entry.rel_path
        library.trash(entry)
        trashed_rel = entry.rel_path
        trashed = library.row(trashed_rel)
        assert trashed is not None and trashed["status"] == "trashed"

        # صورة أخرى بالاسم نفسه، بحجم مختلف
        make_image(path, color=(200, 20, 20), size=(120, 80))
        library.scan()

        row = library.row(trashed_rel)
        assert row is not None and row["status"] == "trashed"
        assert row["content_hash"] == trashed["content_hash"], (
            "سجل صورة السلة كُتب من ملف آخر"
        )
        assert row["thumb"] == trashed["thumb"], "أُسقطت مصغرة صورة السلة"
        fresh = library.row(original_rel)
        assert fresh is not None and fresh["status"] == "ok", (
            "الصورة الجديدة لم تُضف: مسارها ما زال محجوزاً"
        )
        assert fresh["content_hash"] != trashed["content_hash"]
        assert library.last_scan is not None
        assert original_rel not in library.last_scan.trouble, (
            "يُقال إن المسار محجوز وهو ليس كذلك"
        )
    finally:
        library.close()


def test_a_permanent_delete_leaves_no_derived_file_behind(tmp_path: Path) -> None:
    """«حُذفت نهائياً»: لا مصغرة ولا بطاقة ولا معاينة تبقى في Thumbnails.

    حذف المصغرة والبطاقة وحدهما كان يترك ملف المعاينة الكاملة بعد كل حذف
    نهائي: ملف لا صفّ له ولا صورة، ولا طريق للمستخدم إلى حذفه من البرنامج.
    """
    library, path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        library.ensure_fit_thumbnail(entry)
        stem = library.thumbnail_path_for(entry.rel_path).stem
        folder = library.thumbnail_path_for(entry.rel_path).parent
        assert [p.name for p in folder.iterdir() if p.is_file()], "لا ملفات مشتقة"

        library.trash(entry)
        library.purge(library.trashed_entries()[0])

        left = sorted(p.name for p in folder.glob(f"{stem}*") if p.is_file())
        assert left == [], f"بقيت ملفات مشتقة بعد الحذف النهائي: {left}"
        assert not path.exists()
        assert library.trashed_entries() == []
    finally:
        library.close()


def test_emptying_the_trash_removes_every_file_it_counted(tmp_path: Path) -> None:
    """«حُذف نهائياً: 3»: ثلاثة ملفات اختفت من القرص، لا ثلاثة صفوف."""
    (tmp_path / "lib").mkdir()
    library = Library(root=tmp_path / "lib", scan_now=False)
    for index in range(3):
        make_image(
            tmp_path / "lib" / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg",
            (index * 30, 20, 30),
        )
    library.scan()
    try:
        for entry in library.all_entries():
            library.trash(entry)
        files = [path for path in library.trash_dir.rglob("*") if path.is_file()]
        assert len(files) == 3

        report = library.empty_trash()

        assert report.deleted == 3
        assert [path for path in files if path.exists()] == [], (
            "قيل إن السلة فُرّغت وبقيت ملفاتها على القرص"
        )
    finally:
        library.close()


def test_a_duplicate_move_puts_the_file_in_the_trash(tmp_path: Path) -> None:
    """«نُقل إلى السلة: واحدة»: النسخة المكررة ملفاً، لا صفاً فقط."""
    root = tmp_path / "lib"
    make_image(root / "Data" / "d" / "2026-05-01_101010.jpg", (10, 20, 30))
    other = root / "Data" / "d" / "2026-05-02_101010.jpg"
    other.write_bytes((root / "Data" / "d" / "2026-05-01_101010.jpg").read_bytes())
    library = Library(root=root)
    try:
        entries = library.all_entries()
        keep, duplicate = entries[0].rel_path, entries[1].rel_path
        library.link_duplicates([keep, duplicate])
        assert library.verify_duplicate_group([keep, duplicate]).ok

        moved = library.dedupe_group([keep, duplicate], keep)

        assert moved == 1
        assert not (root / "Data" / duplicate).exists(), "المكرر بقي في Data"
        assert (root / "Data" / keep).exists()
        trashed = [path for path in library.trash_dir.rglob("*") if path.is_file()]
        assert trashed, "قيل «نُقل إلى السلة» ولا ملف في السلة"
    finally:
        library.close()


def test_an_exported_photo_is_a_file_with_pixels(tmp_path: Path) -> None:
    """«صُدّرت 2 صور»: ملفان قابلان للفتح، لا سجلّان."""
    root = tmp_path / "lib"
    for index in range(2):
        make_image(root / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg", (index * 40, 30, 60))
    library = Library(root=root)
    try:
        report = library.export_entries(library.all_entries())
        assert report.written == 2
        exported = sorted(library.edited_dir.glob("*.jpg"))
        assert len(exported) == 2
        for path in exported:
            with Image.open(path) as image:
                assert image.size[0] > 0 and image.size[1] > 0
    finally:
        library.close()


def test_clearing_previews_really_frees_the_files(tmp_path: Path) -> None:
    """«حُذفت معاينات وتحرّر حجم»: المجلد فارغ والبايتات عادت للصفر."""
    library, _path = one_photo(tmp_path)
    try:
        entry = library.all_entries()[0]
        library.preview_path(entry)
        assert library.preview_stats()[0] >= 1

        report = library.clear_previews()
        count, freed = report.deleted, report.freed

        assert count >= 1
        assert freed > 0
        assert library.preview_stats() == (0, 0)
    finally:
        library.close()


# -- ما يمنع الجدول من أن يصير زينة ------------------------------------------

# (الفعل كما يظهر في رسالة، اسم الاختبار الذي يتحقق من أثره على القرص)
CLAIMS: list[tuple[str, str]] = [
    ("تمت إضافة الصورة", "test_an_added_photo_is_on_disk_inside_the_library"),
    ("أُضيفت", "test_an_imported_folder_really_copies_every_photo"),
    ("سُمّيت الصورة", "test_a_renamed_photo_keeps_its_file_and_changes_its_name"),
    ("نُقلت الصورة إلى", "test_moving_to_a_category_moves_the_file_itself"),
    ("إلى السلة", "test_trashing_a_photo_moves_the_file_into_the_program_trash"),
    ("استُعيد", "test_restoring_puts_the_file_back_where_it_was"),
    ("حُذفت", "test_purging_one_photo_removes_the_file_from_disk"),
    ("نهائياً", "test_emptying_the_trash_removes_every_file_it_counted"),
    ("نُقل", "test_a_duplicate_move_puts_the_file_in_the_trash"),
    ("صُدّرت", "test_an_exported_photo_is_a_file_with_pixels"),
    ("حُذفت", "test_clearing_previews_really_frees_the_files"),
]


def app_message_sources() -> str:
    """رسائل التطبيق كما تُكتب، بلا جدول الأفعال الذي هو بيانات لا رسائل."""
    ui_dir = Path(__file__).resolve().parent.parent / "ui"
    sources = [
        path.read_text(encoding="utf-8")
        for path in sorted(ui_dir.glob("*.py"))
        if path.name != "labels.py"
    ]
    return "\n".join(sources)


def test_every_claim_in_the_table_is_still_made_by_the_app() -> None:
    """جدول يغطي رسالة حُذفت من التطبيق يطمئن إلى لا شيء."""
    source = app_message_sources()
    missing = [claim for claim, _test in CLAIMS if claim not in source]
    assert missing == [], f"رسائل لم تعد موجودة في التطبيق: {missing}"


def test_every_claim_in_the_table_names_a_test_that_exists_here() -> None:
    """كل فعل يطمئن المستخدم له اختبار في هذا الملف، لا وعد في تعليق."""
    here = {name for name in globals() if name.startswith("test_")}
    missing = [test for _claim, test in CLAIMS if test not in here]
    assert missing == [], f"أفعال بلا اختبار على القرص: {missing}"
