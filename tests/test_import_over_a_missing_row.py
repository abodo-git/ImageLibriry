"""الاستيراد إلى مسار صفّه غائب: الصفّ يُعاد استخدامه، فما يخصّ القديم يُصفَّر.

المسار مفتاح في الفهرس، فالصفّ الغائب يُعاد استخدامه حين يصل ملف إلى مساره.
و``INSERT ... ON CONFLICT DO UPDATE`` كان يكتب ما يصف الملف الجديد ويترك ما
يصف القديم: القصّ والتدوير يُطبَّقان على صورة لم تُقصّ، وبطاقة القديمة تُعرض
مكانها، وبصمة لونها تجعلها نتيجةً في بحث عن لون ليس فيها، وسجلّ فشل المصغرة
يحرمها مصغرتها إلى الأبد (``next_missing_thumbs`` يستثني كل مسار له سجل).

والحدّ الآخر: صورة عائدة بمحتواها نفسه تُبقي قصّها، فهي هي.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library, file_hash


def photo(path: Path, colour: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), colour).save(path, quality=95)
    return path


def edited_library(tmp_path: Path) -> tuple[Library, Path]:
    root = tmp_path / "lib"
    photo(root / "Data" / "p.jpg", (200, 40, 40))
    library = Library(root=root)
    library.scan()
    entry = library.entries["p.jpg"]
    library.ensure_thumbnail(entry)
    library.make_thumbnail(entry, (0.0, 0.0, 0.5, 0.5))
    library.conn.execute(
        "UPDATE items SET rotate = 1, angle = 3.5,"
        " added_at = '2020-01-01 00:00:00' WHERE rel_path = 'p.jpg'"
    )
    library.conn.execute(
        "INSERT INTO duplicate_groups(id) VALUES(1)"
    )
    library.conn.execute(
        "INSERT INTO duplicate_members(group_id, rel_path, size, mtime)"
        " VALUES(1, 'p.jpg', 1, 1.0)"
    )
    library.conn.commit()
    library.record_thumb_failure("p.jpg", "فشل مفتعل")
    library.record_colour_failure("p.jpg", "فشل مفتعل")
    # الصورة تختفي من القرص وحده: صفّها يبقى ويصير missing.
    (root / "Data" / "p.jpg").unlink()
    library.scan()
    assert library.row("p.jpg")["status"] == "missing"
    return library, root


def test_a_new_photo_takes_the_path_without_the_old_photo_s_edits(
    tmp_path: Path,
) -> None:
    library, root = edited_library(tmp_path)
    try:
        assert library.row("p.jpg")["crop"] is not None
        incoming = photo(tmp_path / "outside" / "p.jpg", (40, 40, 200))

        report = library.import_files([incoming])

        assert report.added == 1, report
        row = library.row("p.jpg")
        assert row["content_hash"] == file_hash(root / "Data" / "p.jpg")
        assert row["crop"] is None, f"قصّ صورة قديمة بقي: {row['crop']}"
        assert row["rotate"] == 0, row["rotate"]
        assert row["angle"] == 0, row["angle"]
        assert row["thumb"] is None and row["card"] is None and row["fit"] is None
        assert row["thumb_stamp"] is None, row["thumb_stamp"]
        assert row["colour"] is None, "بصمة لون صورة قديمة على صورة جديدة"
        assert row["added_at"] != "2020-01-01 00:00:00"
        failures = library.conn.execute(
            "SELECT rel_path FROM thumb_failures"
        ).fetchall()
        assert not failures, [tuple(r) for r in failures]
        assert not library.conn.execute("SELECT rel_path FROM colour_failures").fetchall()
        members = library.conn.execute(
            "SELECT rel_path FROM duplicate_members"
        ).fetchall()
        assert not members, [tuple(r) for r in members]
        assert not library.duplicate_groups, library.duplicate_groups
        # ولا سجلّ فشل يحرم الصورة الجديدة مصغرتها.
        assert "p.jpg" in library.next_missing_thumbs()
    finally:
        library.close()


def test_the_memory_follows_the_index_after_the_import(tmp_path: Path) -> None:
    library, root = edited_library(tmp_path)
    try:
        incoming = photo(tmp_path / "outside" / "p.jpg", (40, 40, 200))
        library.import_files([incoming])

        entry = library.entries["p.jpg"]
        assert entry.status == "ok", "الذاكرة تقول غائبة والفهرس يقول موجودة"
        assert entry.content_hash == file_hash(root / "Data" / "p.jpg")
        assert entry.path.exists()
    finally:
        library.close()


def test_the_same_photo_returning_keeps_its_edits(tmp_path: Path) -> None:
    library, root = edited_library(tmp_path)
    try:
        crop = library.row("p.jpg")["crop"]
        keeper = tmp_path / "outside" / "p.jpg"
        photo(keeper, (200, 40, 40))  # نفس اللون والحجم: نفس المحتوى
        same = file_hash(keeper) == library.row("p.jpg")["content_hash"]
        assert same, "الصورة العائدة ليست هي، فالاختبار لا يقيس ما يزعم"

        report = library.import_files([keeper])

        assert report.added == 1, report
        row = library.row("p.jpg")
        assert row["crop"] == crop, "ضاع قصّ صورة عائدة هي نفسها"
        assert row["rotate"] == 1
    finally:
        library.close()
