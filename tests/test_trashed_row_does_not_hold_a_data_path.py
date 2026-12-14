"""صفّ في السلة لا يحتلّ مساراً في Data لا يسكنه.

القاعدة: المفقود ملفه متوقَّع في مكانه، فمفتاحه يبقى. والمحذوف ملفه انتقل
فعلاً، فمفتاحه ينتقل معه. وكانت الحالتان تُعاملان معاملة واحدة، فبقي صفّ في
السلة يحتلّ مسار صورة: صورة جديدة تصل إلى ذلك المسار لا تُضاف، ويُقال للمستخدم
إن المسار محجوز لصورة في السلة. والترحيل ينقل صفوف السلة القائمة.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=False)
    folder = lib.data_dir / "a"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / "p.jpg", quality=92)
    lib.scan()
    yield lib
    lib.close()


def test_a_new_photo_takes_a_trashed_photo_s_old_path(library: Library) -> None:
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.ensure_thumbnail(entry)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    old_name = entry.name
    old_crop = lib.row(entry.rel_path)["crop"]
    lib.trash(entry)

    # مفتاح الصفّ صار مساره في السلة، والمسار في Data حرّ.
    trashed = lib.trashed_entries()
    assert [e.rel_path for e in trashed] == [entry.rel_path]
    assert entry.rel_path.startswith("Trash/")
    assert lib.row("a/p.jpg") is None

    # صورة جديدة تصل إلى المسار القديم نفسه.
    Image.new("RGB", (800, 600), (200, 60, 40)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()

    fresh = lib.row("a/p.jpg")
    assert fresh is not None and fresh["status"] == "ok"
    assert fresh["content_hash"] != lib.row(entry.rel_path)["content_hash"]
    # والمحذوفة بقيت في السلة باسمها وقصّها.
    kept = lib.row(entry.rel_path)
    assert kept["status"] == "trashed"
    assert kept["crop"] == old_crop
    assert lib.entry_from_row(kept).name == old_name
    assert (lib.root / kept["trash_path"]).exists()


def test_purging_a_trashed_photo_removes_its_thumbnail(library: Library) -> None:
    """المصغرة بُنيت للمسار الأصلي، والحذف النهائي يجب أن يجدها."""
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.ensure_thumbnail(entry)
    thumb = lib.thumbnail_path_for(entry.rel_path)
    assert thumb.exists()
    lib.trash(entry)
    assert thumb.exists(), "المصغرة تُحذف مع الحذف النهائي لا مع النقل إلى السلة"

    lib.purge(entry)

    assert not thumb.exists(), "بقيت مصغرة بلا صفّ ولا صورة"
    assert lib.row(entry.rel_path) is None


def test_the_migration_moves_existing_trashed_rows(tmp_path: Path) -> None:
    """مكتبة فيها صفّ سلة بالشكل القديم: يُنقل مفتاحه عند الفتح."""
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=False)
    folder = lib.data_dir / "a"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / "p.jpg", quality=92)
    lib.scan()
    lib.record_thumb_failure("a/p.jpg", "سبب مصغرة")
    # الحالة القديمة بيد: الصفّ على مسار Data وملفه في السلة.
    stamp = "20260101-000000"
    trash_file = lib.trash_dir / stamp / "a" / "p.jpg"
    trash_file.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    shutil.move(str(lib.data_dir / "a" / "p.jpg"), str(trash_file))
    with lib.conn:
        lib.conn.execute(
            "UPDATE items SET status = 'trashed', trash_path = ? WHERE rel_path = ?",
            (f"Trash/{stamp}/a/p.jpg", "a/p.jpg"),
        )
    lib.close()

    again = Library(root=root, scan_now=False)
    try:
        assert again.row("a/p.jpg") is None, "الصفّ ما زال يحتلّ مسار Data"
        row = again.row(f"Trash/{stamp}/a/p.jpg")
        assert row is not None and row["status"] == "trashed"
        paths = [r[0] for r in again.conn.execute("SELECT rel_path FROM thumb_failures")]
        assert paths == [f"Trash/{stamp}/a/p.jpg"], paths
    finally:
        again.close()
