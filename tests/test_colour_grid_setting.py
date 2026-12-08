"""قاعدة: شبكة البصمة إعداد محفوظ، وتغييرها يُبطل البصمات مرة واحدة.

البصمة المقيسة على شبكة 4x4 وبصمة على 8x8 أرقام لا تُقارن: إبقاؤهما معاً
يعني أن نافذة «أقرب الصور لوناً» تقرأ تشابهاً من خلايا مختلفة الحجم. فالتغيير
يمحو ما مضى مرة واحدة، ويقول كم بصمة أُبطلت حتى يعرف المستخدم ما ينتظره.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from test_broken_index import make_image

from core import Library, colour_distance, colour_signature


def library_with_two(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    make_image(folder / "2026-01-01_090000.jpg", color=(200, 40, 40))
    make_image(folder / "2026-01-02_090000.jpg", color=(40, 40, 200))
    return Library(root=tmp_path, scan_now=True)


def test_the_default_grid_is_four_and_nothing_is_saved_yet(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    assert library.colour_grid() == 4


def test_changing_the_grid_clears_every_signature_once(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    library.fill_missing_colours()
    paths = [row["rel_path"] for row in library.conn.execute("SELECT rel_path FROM items")]
    assert paths and all(library.colour_of(path) for path in paths)

    cleared = library.set_colour_grid(8)
    assert cleared == len(paths), "لم تُبطَل كل البصمات"
    assert all(library.colour_of(path) is None for path in paths)
    assert library.colour_grid() == 8

    # الطلب نفسه مرة أخرى لا يمحو شيئاً: لا بصمة تُبنى ثم تُلغى في كل إقلاع
    library.fill_missing_colours()
    assert library.set_colour_grid(8) == 0
    assert all(library.colour_of(path) for path in paths)


def test_a_signature_carries_the_grid_it_was_made_with(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    photo = library.data_dir / "d" / "2026-01-01_090000.jpg"
    assert len(colour_signature(photo, 4) or b"") == 4 * 4 * 3
    assert len(colour_signature(photo, 8) or b"") == 8 * 8 * 3
    assert len(colour_signature(photo, 12) or b"") == 12 * 12 * 3


def test_after_a_grid_change_new_signatures_use_the_new_grid(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    library.set_colour_grid(8)
    library.fill_missing_colours()
    row = library.conn.execute("SELECT rel_path FROM items LIMIT 1").fetchone()
    assert len(library.colour_of(row["rel_path"]) or b"") == 8 * 8 * 3


def test_two_grids_never_compare() -> None:
    assert colour_distance(b"\x00" * 48, b"\x00" * 192) == math.inf
    assert colour_distance(b"\x00" * 48, b"\x00" * 48) == 0.0


def test_an_unsupported_grid_is_refused(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    with pytest.raises(ValueError):
        library.set_colour_grid(7)
    assert library.colour_grid() == 4


def test_the_default_threshold_is_stored_and_does_not_touch_signatures(
    tmp_path: Path,
) -> None:
    """الحد الافتراضي إعداد، والبصمة لا تعرف الحد: تغييره لا يُبطل شيئاً."""
    library = library_with_two(tmp_path)
    assert library.colour_threshold() == 10.0
    library.fill_missing_colours()
    paths = [row["rel_path"] for row in library.conn.execute("SELECT rel_path FROM items")]

    library.set_colour_threshold(6.0)
    assert library.colour_threshold() == 6.0
    assert all(library.colour_of(path) for path in paths), "محا البصمات بلا سبب"


def test_a_threshold_outside_the_range_is_refused(tmp_path: Path) -> None:
    library = library_with_two(tmp_path)
    with pytest.raises(ValueError):
        library.set_colour_threshold(1.0)
    with pytest.raises(ValueError):
        library.set_colour_threshold(41.0)
    assert library.colour_threshold() == 10.0
