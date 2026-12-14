"""نقل صورة إلى تصنيف اسم الهدف فيه محجوز في الفهرس لا على القرص.

الصفّ الذي ملفّه غائب (missing) يبقى مفتاحه، لأن الملف متوقَّع هناك. فاسمه اسم
مشغول وإن لم يكن عليه ملف: المسار مفتاح أساسي في الفهرس. وفحص القرص وحده كان
يترك النقل يختار الاسم، ثم يرفع UPDATE الصفّ `UNIQUE constraint failed:
items.rel_path`، فيُعاد الملف ويرى المستخدم رسالة داخلية لا مخرج فيها — ولا
يستطيع نقل صورته إلى ذلك التصنيف أبداً، والاسم الحرّ موجود بجواره.

والصفّ الغائب لا يُمسّ: هو ادّعاء عن صورته هو، لا عن الصورة الوافدة.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def photo(path: Path, colour: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 90), colour).save(path, quality=95)
    return path


def test_moving_into_a_name_the_index_remembers_as_missing(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    photo(root / "Data" / "a" / "p.jpg", (200, 40, 40))
    photo(root / "Data" / "b" / "p.jpg", (30, 90, 160))
    library = Library(root=root)
    try:
        library.scan()
        entry = library.entries["a/p.jpg"]
        library.ensure_thumbnail(entry)
        moved_bytes = entry.path.read_bytes()
        vanished_hash = library.row("b/p.jpg")["content_hash"]

        # الصورة في b تختفي من القرص وحده: صفّها يبقى ويصير missing.
        (root / "Data" / "b" / "p.jpg").unlink()
        library.scan()
        assert library.row("b/p.jpg")["status"] == "missing"

        moved = library.move_to_category(entry, "b")

        assert moved.rel_path == "b/p_2.jpg", moved.rel_path
        assert not (root / "Data" / "a" / "p.jpg").exists(), "بقي الملف في مكانه"
        landed = root / "Data" / "b" / "p_2.jpg"
        assert landed.read_bytes() == moved_bytes, "الصورة وصلت بغير بايتاتها"
        # الصفّ الغائب ما زال يدّعي ما كان يدّعيه عن صورته.
        vanished = library.row("b/p.jpg")
        assert vanished["status"] == "missing"
        assert vanished["content_hash"] == vanished_hash
        # والصفّ الوافد صفٌّ واحد في مساره الجديد، ومصغرته معه.
        assert library.row("b/p_2.jpg") is not None
        assert library.row("a/p.jpg") is None
        thumb = library.row("b/p_2.jpg")["thumb"]
        assert thumb is not None and (root / thumb).exists(), thumb
        assert list(library.all_entries())
        assert library.row("b/p_2.jpg")["thumb"] != library.row("b/p.jpg")["thumb"]
    finally:
        library.close()


def test_moving_inside_its_own_folder_keeps_its_name(tmp_path: Path) -> None:
    """الاسم الذي يحجزه الصفّ نفسه ليس ازدحاماً: لا `_2` بلا سبب."""
    root = tmp_path / "lib"
    photo(root / "Data" / "a" / "p.jpg", (200, 40, 40))
    library = Library(root=root)
    try:
        library.scan()
        entry = library.entries["a/p.jpg"]
        moved = library.move_to_category(entry, "a")
        assert moved.rel_path == "a/p.jpg", moved.rel_path
        assert sorted(p.name for p in (root / "Data" / "a").iterdir()) == ["p.jpg"]
    finally:
        library.close()
