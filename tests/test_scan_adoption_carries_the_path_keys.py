"""الفحص يعيد الصورة إلى سجلها حين تتغيّر مسارها من خارج البرنامج.

النقل أو إعادة التسمية في Explorer يجعل الصورة بمسار جديد، والبصمة تعرّفها
فتُعاد بياناتها الوصفية معها بدل أن تُفقد. وكان الصفّ ينتقل ومعه عضوية التكرار،
ويبقى سجلّا فشل المصغرة واللون على المسار القديم، ويبقى الكائن القديم في خريطة
الذاكرة بلا صفّ.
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
    (lib.data_dir / "a").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30, 90, 160)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()
    yield lib
    lib.close()


def test_a_file_moved_outside_the_app_takes_its_records_with_it(
    library: Library,
) -> None:
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.ensure_thumbnail(entry)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    lib.record_thumb_failure(entry.rel_path, "سبب مصغرة")
    lib.record_colour_failure(entry.rel_path, "سبب لون")
    crop_before = lib.row(entry.rel_path)["crop"]

    (lib.data_dir / "b").mkdir()
    (lib.data_dir / "a" / "p.jpg").rename(lib.data_dir / "b" / "p.jpg")
    lib.scan()

    # الصفّ تبع الملف، وبياناته الوصفية معه.
    assert lib.row("a/p.jpg") is None
    row = lib.row("b/p.jpg")
    assert row is not None and row["crop"] == crop_before
    # وسجلّا الفشل تبعاه.
    for table in ("thumb_failures", "colour_failures"):
        paths = [r[0] for r in lib.conn.execute(f"SELECT rel_path FROM {table}")]
        assert paths == ["b/p.jpg"], f"{table}: {paths}"
    # ولا كائن قديم في الذاكرة لمسار لا صفّ له.
    assert "a/p.jpg" not in lib.entries, sorted(lib.entries.keys())


def test_the_old_path_is_free_for_a_new_photo(library: Library) -> None:
    """العاقبة: سجلّ عالق على المسار القديم كان يحرم الصورة التالية من مصغرتها."""
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.record_thumb_failure(entry.rel_path, "تعذّرت قراءة الصورة")

    (lib.data_dir / "b").mkdir()
    (lib.data_dir / "a" / "p.jpg").rename(lib.data_dir / "b" / "p.jpg")
    lib.scan()

    Image.new("RGB", (800, 600), (200, 60, 40)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()

    assert lib.row("a/p.jpg") is not None
    assert "a/p.jpg" in lib.next_missing_thumbs(50), "الصورة محرومة من مصغرتها"
    lib.fill_missing_thumbs(10)
    assert lib.row("a/p.jpg")["thumb"] is not None
