"""قاعدة: الصف المبرَّر يملأ العرض، ولا يمدّ صورة واحدة إلى ارتفاع النافذة.

الخطأ هنا لا يظهر في اختبار منطقي بل في صفّ فارغ على الشاشة، أو في صورة عريضة
واحدة تُمدّ إلى ما لا نهاية. كل رقم في هذه الملفات مقيس، لا موصوف.
"""

from __future__ import annotations

import pytest
from PIL import Image

from ui.justified import AspectCache, aspect_from_file, pack_rows

WIDTH = 1000.0
TARGET = 180.0
GAP = 10.0


def test_squares_fill_one_row_and_share_the_width() -> None:
    rows = pack_rows([1.0] * 6, WIDTH, TARGET, GAP)
    assert len(rows) == 1
    row = rows[0]
    assert row.indices == (0, 1, 2, 3, 4, 5)
    assert row.total_width == pytest.approx(WIDTH)
    assert row.height <= TARGET, "الصف تجاوز الهدف بدل أن يملأ العرض"
    assert row.height == pytest.approx((WIDTH - GAP * 5) / 6)


def test_a_wide_panorama_gets_its_own_short_row() -> None:
    rows = pack_rows([6.0, 1.0, 1.0], WIDTH, TARGET, GAP)
    assert rows[0].indices == (0,)
    assert rows[0].height == pytest.approx(WIDTH / 6.0)
    assert rows[0].total_width == pytest.approx(WIDTH)
    assert rows[0].height < TARGET


def test_a_tall_portrait_alone_keeps_the_target_height() -> None:
    """صورة واحدة طويلة لا تُمدّ إلى 2000 بكسل: الصف الأخير يبقى على الهدف."""
    rows = pack_rows([0.5], WIDTH, TARGET, GAP)
    assert len(rows) == 1
    assert rows[0].height == pytest.approx(TARGET)
    assert rows[0].total_width < WIDTH, "صورة واحدة لا تملأ العرض، ولا يجوز أن تُمدّ"


def test_every_row_but_the_last_fills_the_width() -> None:
    aspects = [1.0, 0.66, 1.5, 0.5, 6.0, 1.33, 0.8, 1.0, 1.0, 0.75]
    rows = pack_rows(aspects, WIDTH, TARGET, GAP)
    for row in rows[:-1]:
        assert row.total_width == pytest.approx(WIDTH), row
    assert rows[-1].height == pytest.approx(TARGET)


def test_a_missing_or_broken_aspect_is_treated_as_a_square() -> None:
    rows = pack_rows([0.0, -2.0, 1.0], WIDTH, TARGET, GAP)
    for row in rows:
        for width in row.widths:
            assert width > 0
    assert sum(len(row.indices) for row in rows) == 3


def test_nothing_in_nothing_out() -> None:
    assert pack_rows([], WIDTH, TARGET, GAP) == []
    assert pack_rows([1.0], 0.0, TARGET, GAP) == []
    assert pack_rows([1.0], WIDTH, 0.0, GAP) == []


def test_the_aspect_comes_from_the_file_header(tmp_path) -> None:
    wide = tmp_path / "wide.jpg"
    Image.new("RGB", (400, 100), (10, 20, 30)).save(wide)
    assert aspect_from_file(wide) == pytest.approx(4.0)
    assert aspect_from_file(tmp_path / "missing.jpg") == 1.0


def test_the_cache_reads_each_file_once_and_rereads_after_a_change(tmp_path) -> None:
    picture = tmp_path / "one.jpg"
    Image.new("RGB", (300, 100), (10, 20, 30)).save(picture)
    cache = AspectCache()
    assert cache.aspect("one", picture) == pytest.approx(3.0)
    assert cache.aspect("one", picture) == pytest.approx(3.0)
    assert cache.reads == 1, "الصورة قُرئت مرتين في الرسمة نفسها"

    Image.new("RGB", (100, 300), (10, 20, 30)).save(picture)
    import os

    os.utime(picture, (picture.stat().st_atime, picture.stat().st_mtime + 5))
    assert cache.aspect("one", picture) == pytest.approx(1 / 3)
    assert cache.reads == 2, "المصغرة تغيّرت والنسبة القديمة بقيت"
