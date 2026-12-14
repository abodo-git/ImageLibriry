"""النقل يحمل معه كل ما مفتاحه المسار، ولا يترك شيئاً على القديم.

المسار مفتاح في أكثر من مكان: الصفّ نفسه، ومسارات المصغرة والبطاقة والمصغرة
الكاملة، وعضوية مجموعة التكرار، وسجلّا فشل المصغرة واللون، وفهرس البحث،
وذاكرة المكتبة. النقل كان يحمل الصفّ والملفات وعضوية التكرار، ويترك سجلَّي
الفشل على المسار القديم. أثره المقيس: صورة سليمة تصل إلى ذلك المسار لا تُعرض
لبناء مصغرة أبداً، لأن ``next_missing_thumbs`` يستثني كل مسار له سجل فشل.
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
    Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / "twin.jpg", quality=92)
    lib.scan()
    yield lib
    lib.close()


def _entry(lib: Library, rel_path: str):
    return next(e for e in lib.entries.values() if e.rel_path == rel_path)


def test_a_move_carries_every_path_key(library: Library) -> None:
    lib = library
    entry = _entry(lib, "a/p.jpg")
    lib.ensure_thumbnail(entry)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    lib.link_duplicates(["a/p.jpg", "a/twin.jpg"])
    lib.record_thumb_failure("a/p.jpg", "سبب مصغرة")
    lib.record_colour_failure("a/p.jpg", "سبب لون")
    old = "a/p.jpg"
    old_thumb = lib.thumbnail_path_for(old)
    old_fit = lib.fit_thumbnail_path_for(old)
    row_before = lib.row(old)
    old_card = (lib.root / row_before["card"]) if row_before["card"] else None
    assert old_thumb.exists()
    assert old_card is not None and old_card.exists()

    moved = lib.move_to_category(entry, "b")
    new = moved.rel_path

    # الملفات: لا شيء بقي على القديم، ولا شيء فُقد.
    assert not (lib.data_dir / old).exists()
    assert not old_thumb.exists()
    assert old_card is not None and not old_card.exists()
    assert not old_fit.exists()
    assert (lib.data_dir / new).exists()
    assert lib.thumbnail_path_for(new).exists()

    # الصفّ: ما يخصّ الصورة يبقى، وما يخصّ المسار يتبعه.
    row = lib.row(new)
    assert row["crop"] == row_before["crop"] and row["crop"] is not None
    assert row["colour"] is not None
    assert row["thumb"] and (lib.root / row["thumb"]).exists()
    assert row["card"] and (lib.root / row["card"]).exists()
    assert lib.row(old) is None
    paths = sorted(r[0] for r in lib.conn.execute("SELECT rel_path FROM items"))
    assert paths == sorted([new, "a/twin.jpg"])

    # سجلّا الفشل: يتبعان الصورة، ولا يبقيان على المسار القديم.
    for table in ("thumb_failures", "colour_failures"):
        paths = [r[0] for r in lib.conn.execute(f"SELECT rel_path FROM {table}")]
        assert paths == [new], f"{table}: {paths}"

    # عضوية التكرار وفهرس البحث.
    members = [r[0] for r in lib.conn.execute("SELECT rel_path FROM duplicate_members")]
    assert new in members and old not in members
    assert new in [e.rel_path for e in lib.search("p.jpg")]
    assert old not in [e.rel_path for e in lib.search("p.jpg")]


def test_a_photo_arriving_at_the_old_path_still_gets_a_thumbnail(library: Library) -> None:
    """العاقبة المقيسة: سجلّ فشل عالق على مسار يحرم الصورة التالية من مصغرتها."""
    lib = library
    entry = _entry(lib, "a/p.jpg")
    lib.record_thumb_failure("a/p.jpg", "تعذّرت قراءة الصورة")
    lib.move_to_category(entry, "b")

    # صورة سليمة تصل إلى المسار القديم نفسه.
    Image.new("RGB", (800, 600), (200, 60, 40)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()

    assert lib.row("a/p.jpg") is not None
    assert "a/p.jpg" in lib.next_missing_thumbs(50), "الصورة محرومة من مصغرتها"
    lib.fill_missing_thumbs(10)
    assert lib.row("a/p.jpg")["thumb"] is not None
