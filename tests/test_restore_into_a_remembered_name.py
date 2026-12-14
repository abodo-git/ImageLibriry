"""عودة صورة من السلة إلى مسار صار فيه صفّ صورة أخرى.

الملف العائد هو الأصل، والصفّ الذي في المسار هو الدخيل. لكن الدخيل هنا قد
يكون ادّعاءً بلا ملف: صفّ صورته غائبة (missing) يحتفظ بمفتاحه لأن ملفه
متوقَّع هناك. وفحص القرص وحده كان يختار الاسم (الملف غير موجود)، ثم يرفع
``UPDATE`` الصفّ `UNIQUE constraint failed: items.rel_path` **بعد** أن يكون
الملف قد خرج من السلة: فيبقى الصفّ يقول «في السلة» وملفه في Data بلا صفّ،
وتظهر الصورة في السلة بلا ملف. لا تراجع في هذا المسار.

الحكم: العائد يأخذ اسماً حرّاً ويُقال اسمه، والادّعاء الغائب يبقى على مساره.
نقل الادّعاء يعني القول إن الملف الضائع متوقَّع في مكان لم يكن فيه، فلا
يُتعرَّف عليه إن عاد إلى مساره.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def photo(path: Path, colour: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), colour).save(path, quality=95)
    return path


def library_with_a_trashed_photo(tmp_path: Path) -> tuple[Library, Path]:
    root = tmp_path / "lib"
    photo(root / "Data" / "p.jpg", (200, 40, 40))
    library = Library(root=root)
    library.scan()
    entry = library.entries["p.jpg"]
    library.ensure_thumbnail(entry)
    library.make_thumbnail(entry, (0.0, 0.0, 0.5, 0.5))
    library.trash(entry)
    assert library.trashed_entries()
    return library, root


def trash_files(root: Path) -> list[Path]:
    return [p for p in (root / "Trash").rglob("*") if p.is_file()]


def test_restoring_into_a_name_a_missing_row_holds(tmp_path: Path) -> None:
    library, root = library_with_a_trashed_photo(tmp_path)
    try:
        trashed = library.trashed_entries()[0]
        returned_bytes = (root / trashed.rel_path).read_bytes()
        crop = library.row(trashed.rel_path)["crop"]
        date = library.row(trashed.rel_path)["date"]

        # صورة أخرى تدخل المكتبة بالاسم نفسه، ثم يختفي ملفها وحده.
        photo(root / "Data" / "p.jpg", (40, 40, 200))
        library.scan()
        interloper_hash = library.row("p.jpg")["content_hash"]
        (root / "Data" / "p.jpg").unlink()
        library.scan()
        assert library.row("p.jpg")["status"] == "missing"

        restored = library.restore_from_trash(trashed)

        assert restored.rel_path == "p_2.jpg", restored.rel_path
        landed = root / "Data" / "p_2.jpg"
        assert landed.read_bytes() == returned_bytes, "عادت الصورة بغير بايتاتها"
        row = library.row("p_2.jpg")
        assert row["status"] == "ok"
        assert row["trash_path"] is None
        assert row["date"] == date and row["crop"] == crop, "ضاع تاريخها أو قصّها"
        # الادّعاء الغائب ما زال على مساره وببصمته.
        interloper = library.row("p.jpg")
        assert interloper["status"] == "missing"
        assert interloper["content_hash"] == interloper_hash
        # ولا ملف بقي في السلة ولا صفّ يدّعي أنه فيها.
        assert trash_files(root) == []
        assert not [
            r for r in library.conn.execute("SELECT status FROM items")
            if r["status"] == "trashed"
        ]
        # والذاكرة تتبع: المفتاح الجديد صورة موجودة.
        assert library.entries["p_2.jpg"].status == "ok"
        assert library.entries["p_2.jpg"].path.exists()
    finally:
        library.close()


def test_restoring_when_the_name_is_free_keeps_it(tmp_path: Path) -> None:
    library, root = library_with_a_trashed_photo(tmp_path)
    try:
        trashed = library.trashed_entries()[0]
        restored = library.restore_from_trash(trashed)
        assert restored.rel_path == "p.jpg", restored.rel_path
        assert sorted(p.name for p in (root / "Data").iterdir()) == ["p.jpg"]
    finally:
        library.close()


def test_restoring_does_not_touch_a_file_that_holds_the_name(
    tmp_path: Path,
) -> None:
    library, root = library_with_a_trashed_photo(tmp_path)
    try:
        trashed = library.trashed_entries()[0]
        occupant = photo(root / "Data" / "p.jpg", (40, 40, 200))
        library.scan()
        occupant_bytes = occupant.read_bytes()

        restored = library.restore_from_trash(trashed)

        assert restored.rel_path == "p_2.jpg", restored.rel_path
        assert occupant.read_bytes() == occupant_bytes, "كُتب فوق صورة موجودة"
    finally:
        library.close()
