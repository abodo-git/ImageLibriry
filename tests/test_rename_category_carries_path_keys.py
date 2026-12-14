"""إعادة تسمية تصنيف تحمل معها كل ما مفتاحه المسار، لكل صورة فيه.

هي النقل نفسه بمفتاح آخر، لكنها تغيّر مسار كل صورة في المجلد دفعةً واحدة.
وكانت تحمل الصفّ والملفات وعضوية التكرار، وتترك سجلَّي فشل المصغرة واللون على
المسارات القديمة - وهي العاقبة نفسها المقيسة في النقل: أوّل صورة تسكن ذلك
المسار لاحقاً لا تُعرض لبناء مصغرة أبداً.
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
    folder = lib.data_dir / "old"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("p.jpg", "q.jpg"):
        Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / name, quality=92)
    lib.scan()
    yield lib
    lib.close()


def test_renaming_a_category_carries_every_path_key(library: Library) -> None:
    lib = library
    entry = next(e for e in lib.entries.values() if e.rel_path == "old/p.jpg")
    lib.ensure_thumbnail(entry)
    lib.record_thumb_failure("old/p.jpg", "سبب مصغرة")
    lib.record_colour_failure("old/p.jpg", "سبب لون")
    old_thumb = lib.thumbnail_path_for("old/p.jpg")
    assert old_thumb.exists()

    moved = lib.rename_category("old", "new")
    assert moved == 2

    # لا شيء على القديم، ولا شيء فُقد.
    assert not (lib.data_dir / "old").exists()
    assert not old_thumb.exists()
    assert (lib.data_dir / "new" / "p.jpg").exists()
    assert lib.thumbnail_path_for("new/p.jpg").exists()
    row = lib.row("new/p.jpg")
    assert row["thumb"] and (lib.root / row["thumb"]).exists()
    assert row["colour"] is not None

    # وسجلّا الفشل تبعا الصورة.
    for table in ("thumb_failures", "colour_failures"):
        paths = [r[0] for r in lib.conn.execute(f"SELECT rel_path FROM {table}")]
        assert paths == ["new/p.jpg"], f"{table}: {paths}"


def test_a_photo_arriving_at_the_old_category_path_gets_a_thumbnail(
    library: Library,
) -> None:
    """العاقبة: سجلّ عالق على المسار القديم يحرم أول صورة تسكنه من مصغرتها."""
    lib = library
    lib.record_thumb_failure("old/p.jpg", "تعذّرت قراءة الصورة")
    lib.rename_category("old", "new")

    (lib.data_dir / "old").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (200, 60, 40)).save(
        lib.data_dir / "old" / "p.jpg", quality=92
    )
    lib.scan()

    assert lib.row("old/p.jpg") is not None
    assert "old/p.jpg" in lib.next_missing_thumbs(50), "الصورة محرومة من مصغرتها"
    lib.fill_missing_thumbs(10)
    assert lib.row("old/p.jpg")["thumb"] is not None
