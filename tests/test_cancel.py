"""الإيقاف في منتصف الاستيراد: يقول أين وقف، والمخرج يُجرَّب فعلاً."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library, photo_count
from ui import bulk as bulk_module


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def test_cancelling_says_where_it_stopped_and_the_way_out_is_true(tmp_path: Path) -> None:
    """الإيقاف بعد صورتين من خمس: العدد يظهر، وإعادة الاستيراد تُكمل الباقي."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(5):
        make_image(source / f"2026-01-0{index + 1}_101010.jpg", (10 * index, 20, 30))

    report = library.import_folder(
        source, should_stop=lambda: library.count("ok") >= 2
    )

    assert report.cancelled
    assert report.planned == 5
    assert report.added == 2
    summary = bulk_module.BulkImportScreen._import_summary(report)
    assert f"أُوقف الاستيراد بعد {photo_count(2, accusative=True)} من {photo_count(5)}" in summary
    assert "أعد الاستيراد لإكمال الباقي" in summary

    # المخرج مكتوب في الرسالة، فيُجرَّب: التشغيل الثاني يُكمل ولا يكرّر.
    again = library.import_folder(source)
    assert again.added == 3
    assert again.skipped == 2
    assert not again.cancelled
    assert library.count("ok") == 5
    library.close()


def test_cancelling_during_the_walk_does_not_claim_a_total(tmp_path: Path) -> None:
    """المشي نفسه أُلغي: العدد الكلي غير معروف، فلا يُدّعى."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    make_image(source / "أ.jpg")

    report = library.import_folder(source, should_stop=lambda: True)

    assert report.cancelled
    assert report.planned == 0
    summary = bulk_module.BulkImportScreen._import_summary(report)
    assert "أُوقف الاستيراد" in summary
    assert " من " not in summary
    library.close()


def test_a_rescan_can_be_stopped_and_marks_nothing_missing(tmp_path: Path) -> None:
    """إيقاف القراءة الكاملة: يقول كم قرأ من كم، ولا يعلّم بقية الصور مفقودة."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(5):
        make_image(source / f"2026-01-0{index + 1}_101010.jpg", (10 * index, 20, 30))
    library.import_folder(source)

    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 2

    report = library.rescan_from_disk(should_stop=stop)

    assert report.cancelled
    assert report.checked == 2
    assert report.planned == 5
    assert library.count("missing") == 0
    library.close()


def test_exporting_a_selection_can_be_stopped_and_keeps_what_it_wrote(
    tmp_path: Path,
) -> None:
    """إيقاف التصدير: ما كُتب يبقى مكتوباً كاملاً، والباقي لا يُمسّ."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(4):
        make_image(source / f"2026-01-0{index + 1}_101010.jpg", (10 * index, 20, 30))
    library.import_folder(source)
    entries = library.all_entries()

    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 2

    report = library.export_entries(entries, should_stop=stop)

    assert report.cancelled
    assert report.written == 2
    assert report.planned == 4
    assert len(list(library.edited_dir.rglob("*.jpg"))) == 2
    library.close()


def test_trashing_a_selection_can_be_stopped_and_undo_restores_only_what_moved(
    tmp_path: Path,
) -> None:
    """إيقاف الحذف: ما نُقل وحده هو ما يعيده التراجع، والباقي لم يُمسّ."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(4):
        make_image(source / f"2026-01-0{index + 1}_101010.jpg", (10 * index, 20, 30))
    library.import_folder(source)
    entries = library.all_entries()

    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 2

    report = library.trash_entries(entries, should_stop=stop)

    assert report.cancelled
    assert report.trashed == 2
    assert len(report.done) == 2
    assert library.count("ok") == 2
    assert library.count("trashed") == 2

    for entry in report.done:
        library.restore_from_trash(entry)
    assert library.count("ok") == 4
    library.close()
