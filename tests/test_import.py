"""استيراد مجلد: الشجرة العربية، ومنع التكرار، والاستثناءات، والإلغاء."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


def make_image(path: Path, color=(20, 40, 60), size=(60, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    root.mkdir()
    return Library(root=root)


def test_a_folder_is_imported_recursively_with_its_arabic_subfolders(
    tmp_path: Path,
) -> None:
    source = tmp_path / "src" / "رحلاتي"
    make_image(source / "الجبل" / "صورة1.jpg")
    make_image(source / "الجبل" / "أعمق" / "صورة2.jpg", (90, 20, 20))
    (source / "ملاحظات.txt").write_text("x", encoding="utf-8")

    library = make_library(tmp_path)
    report = library.import_folder(source)
    assert (report.added, report.skipped, report.failed) == (2, 0, 0)
    assert report.target == "رحلاتي"
    assert sorted(entry.rel_path for entry in library.all_entries()) == [
        "رحلاتي/الجبل/أعمق/صورة2.jpg",
        "رحلاتي/الجبل/صورة1.jpg",
    ]
    library.close()


def test_a_second_run_adds_nothing_and_says_how_many_it_skipped(
    tmp_path: Path,
) -> None:
    """يشير إلى مجلد استورده بعضه: يُضاف الجديد فقط، والباقي يُعدّ لا يُخفى."""
    source = tmp_path / "src" / "مجلد"
    make_image(source / "أ.jpg")
    library = make_library(tmp_path)
    library.import_folder(source)

    make_image(source / "ب.jpg", (10, 120, 40))
    report = library.import_folder(source)
    assert (report.added, report.skipped) == (1, 1)
    assert library.count() == 2
    library.close()


def test_a_photo_already_in_the_library_under_another_name_is_skipped(
    tmp_path: Path,
) -> None:
    """نفس المحتوى باسم آخر لا يُخزَّن مرتين."""
    library = make_library(tmp_path)
    make_image(library.data_dir / "d" / "أصلية.jpg", (7, 7, 7))
    library.scan()

    source = tmp_path / "src" / "مجلد"
    make_image(source / "نسخة.jpg", (7, 7, 7))  # نفس البايتات
    report = library.import_folder(source)
    assert (report.added, report.skipped) == (0, 1)
    assert library.count() == 1
    library.close()


def test_the_library_itself_is_never_imported_even_inside_the_chosen_folder(
    tmp_path: Path,
) -> None:
    """مجلد أعلى يحتوي مكتبة البرنامج: تُستورد الصور الأخرى فقط."""
    source = tmp_path / "src"
    library_root = source / "lib"
    library_root.mkdir(parents=True)
    library = Library(root=library_root)
    make_image(library.data_dir / "d" / "داخل.jpg")
    library.scan()
    make_image(source / "خارج.jpg", (200, 100, 30))

    report = library.import_folder(source)
    assert report.added == 1
    # الصورة التي كانت في المكتبة بقيت في مكانها ولم تُنسخ إلى نفسها
    assert [entry.rel_path for entry in library.all_entries() if "داخل" in entry.rel_path] == [
        "d/داخل.jpg"
    ]
    # والمستورد هو الصورة الخارجية وحدها، لا مجلد المكتبة الذي داخل المجلد المختار
    assert sorted(entry.rel_path for entry in library.all_entries()) == [
        "d/داخل.jpg",
        "src/خارج.jpg",
    ]
    library.close()


def test_a_folder_inside_the_library_is_refused(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    (library.data_dir / "d").mkdir(parents=True)
    with pytest.raises(ValueError, match="داخل مكتبتك"):
        library.import_folder(library.data_dir)
    with pytest.raises(ValueError, match="البرنامج"):
        library.import_folder(library.thumbs_dir)
    library.close()


def test_cancelling_stops_between_files(tmp_path: Path) -> None:
    source = tmp_path / "src" / "كثير"
    for index in range(6):
        make_image(source / f"{index}.jpg", (index * 20, 30, 60))
    library = make_library(tmp_path)
    seen: list[int] = []

    def stop() -> bool:
        return len(seen) >= 2

    report = library.import_folder(
        source, progress=lambda done, total, name: seen.append(done), should_stop=stop
    )
    assert report.cancelled is True
    assert report.added == 2
    assert library.count() == 2
    library.close()


def test_progress_reports_every_file_and_ends_at_the_total(tmp_path: Path) -> None:
    source = tmp_path / "src" / "مجلد"
    for index in range(3):
        make_image(source / f"{index}.jpg", (index * 30, 10, 10))
    library = make_library(tmp_path)
    calls: list[tuple[int, int]] = []
    report = library.import_folder(
        source, progress=lambda done, total, name: calls.append((done, total))
    )
    assert report.added == 3
    assert calls[-1] == (3, 3)
    assert [done for done, _total in calls] == [0, 1, 2, 3]
    library.close()


def test_counting_reports_the_tree_before_the_first_copy(tmp_path: Path) -> None:
    """المشي أولاً: العدد الكلي معروف قبل أول نسخة، فلا يقف العرض بلا رقم."""
    source = tmp_path / "src" / "مجلد"
    for index in range(4):
        make_image(source / f"{index}.jpg", (index * 25, 40, 70))
    library = make_library(tmp_path)
    order: list[tuple] = []
    report = library.import_folder(
        source,
        counting=lambda found: order.append(("count", found)),
        progress=lambda done, total, name: order.append(("copy", done, total)),
    )
    assert report.added == 4
    first_copy = next(index for index, item in enumerate(order) if item[0] == "copy")
    # كل ما قبل أول نسخة عدٌّ، وآخره يقول العدد الكلي، وأول نسخة تبدأ من 0 من 4
    assert all(item[0] == "count" for item in order[:first_copy])
    assert order[first_copy - 1] == ("count", 4)
    assert order[first_copy] == ("copy", 0, 4)
    library.close()


def test_a_failed_copy_names_the_file_it_failed_on(tmp_path: Path, monkeypatch) -> None:
    """العدد والسبب لا يدلّان على أي صورة، فيبقى صاحبها يجرّب المجلد كله."""
    source = tmp_path / "src"
    make_image(source / "سليمة.jpg")
    make_image(source / "تالفة.jpg", (200, 30, 30))
    library = make_library(tmp_path)

    real_copy = __import__("shutil").copy2

    def refuse_one(src, dst, *args, **kwargs):
        if Path(src).name == "تالفة.jpg":
            raise OSError(13, "Permission denied")
        return real_copy(src, dst, *args, **kwargs)

    monkeypatch.setattr("shutil.copy2", refuse_one)
    report = library.import_folder(source)
    library.close()

    assert report.failed == 1
    assert report.failure_name == "تالفة.jpg"
    assert report.failure


def test_the_import_summary_names_the_first_failed_file() -> None:
    from core import ImportReport
    from ui.bulk import BulkImportScreen

    report = ImportReport(failed=2, failure="لا صلاحية للكتابة في مجلد المكتبة")
    report.failure_name = "تالفة.jpg"
    said = BulkImportScreen._import_summary(report)
    assert "تالفة.jpg" in said
    assert "لا صلاحية" in said
