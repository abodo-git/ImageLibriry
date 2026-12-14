"""لا يبقى معاملة كتابة مفتوحة على اتصال الفهرس بعد أي عملية عامة.

معاملة مفتوحة تحبس عامل المصغرات: كل كتابة منه تنتظر مهلة القفل عشر ثوانٍ ثم
تُسجَّل فشلاً للصورة، فيبقى الظل رمادياً بلا سبب ظاهر، وزر «أعد المحاولة» هو
المخرج الوحيد. الحالة يمكن صنعها يدوياً (تارك المعاملة مفتوحاً)، فالسؤال الذي
يجيب عنه هذا الملف: هل تصل إليها عملية من عمليات التطبيق؟

كل عملية تُنفَّذ ثم يُسأل الفهرس نفسه: هل ما زلت داخل معاملة؟
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from core import Library


def make_image(path: Path, color: tuple[int, int, int] = (20, 40, 60)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), color).save(path, "JPEG", quality=90)
    return path


def _no_open_transaction(library: Library, label: str) -> None:
    assert not library.conn.in_transaction, f"معاملة كتابة مفتوحة بعد: {label}"


def test_every_public_operation_leaves_no_write_transaction_open(tmp_path: Path) -> None:
    for index in range(4):
        name = f"2026-05-0{index + 1}_101010.jpg"
        make_image(tmp_path / "Data" / "d" / name, (10 * index, 40, 60))
    incoming = make_image(tmp_path / "incoming" / "2026-06-01_121212.jpg", (200, 30, 30))

    library = Library(root=tmp_path)
    try:
        steps: list[tuple[str, object]] = []

        def run(label: str, action) -> None:
            steps.append((label, action))
            action()
            _no_open_transaction(library, label)

        entries = library.all_entries()
        first, second = entries[0], entries[1]

        run("scan", library.scan)
        run("rename", lambda: library.rename(first, "اسم جديد"))
        run("set_angle", lambda: library.set_angle(first, 1.5))
        run("ensure_thumbnail", lambda: library.ensure_thumbnail(first))
        run("preview_path", lambda: library.preview_path(first))
        run("record_thumb_failure", lambda: library.record_thumb_failure("d/لا-يوجد.jpg", "سبب"))
        run("clear_thumb_failures", library.clear_thumb_failures)
        run("create_category", lambda: library.create_category("سفر"))
        run("move_to_category", lambda: library.move_to_category(second, "سفر"))
        run("export_entry", lambda: library.export_entry(first))
        run("trash", lambda: library.trash(second))
        run("restore_from_trash", lambda: library.restore_from_trash(second))
        run("import_folder", lambda: library.import_folder(incoming.parent))
        stamp = datetime(2026, 6, 1, 12, 12, 12)
        run(
            "add_image",
            lambda: library.add_image(incoming, "اسم", stamp, date_source="name"),
        )
        run("rescan_from_disk", library.rescan_from_disk)
        run("link_duplicates", lambda: library.link_duplicates([first.rel_path, second.rel_path]))
        run("duplicate_groups_live_paths", library.duplicate_groups_live_paths)
        run("purge", lambda: library.purge(second))
        run("empty_trash", library.empty_trash)
        run("close", library.close)
    finally:
        library.close()

