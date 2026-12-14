"""تغيّر محتوى الملف يُسقط القص والتدوير والتسوية، ويقول ذلك.

تلك إعدادات تصف بكسلات الصورة السابقة. فإذا استُبدل الملف بصورة أخرى بقيت
تُقصّ بمنطقة لا تخصّها، بلا كلمة. والبرنامج لا يفرّق بين نسخة مصحّحة من
الصورة نفسها وصورة أخرى بالاسم نفسه، فالقاعدة الواحدة الصادقة خير من قاعدة
تحاول التمييز بلا دليل - والقيمة تُقال لا تُسقط صامتة.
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


def test_a_replaced_photo_loses_edits_measured_on_the_old_pixels(
    library: Library,
) -> None:
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.ensure_thumbnail(entry)
    lib.rotate_entry(entry, 1)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    row = lib.row(entry.rel_path)
    assert row["crop"] is not None and row["rotate"] != 0

    # صورة أخرى بالاسم نفسه، بمقاس مختلف.
    Image.new("RGB", (1200, 400), (200, 60, 40)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()
    report = lib.last_scan

    row = lib.row(entry.rel_path)
    assert row["crop"] is None, "بقي قصّ يصف بكسلات الصورة السابقة"
    assert row["rotate"] == 0
    assert row["angle"] == 0
    # ويُقال ذلك، لا يُسقط صامتاً.
    assert report.cleared_edits == 1
    assert report.cleared_edits_name == "p.jpg"
    assert "أُسقط قصّها" in report.trouble, report.trouble
    assert "تغيّر محتوى" in report.trouble


def test_an_unchanged_photo_keeps_its_edits(library: Library) -> None:
    """ضبط مقابل: الفحص لا يمسّ قصّ صورة لم يتغيّر محتواها."""
    lib = library
    entry = next(iter(lib.entries.values()))
    lib.ensure_thumbnail(entry)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    crop = lib.row(entry.rel_path)["crop"]

    lib.scan()
    report = lib.last_scan

    assert lib.row(entry.rel_path)["crop"] == crop
    assert report.cleared_edits == 0
    assert "أُسقط" not in report.trouble
