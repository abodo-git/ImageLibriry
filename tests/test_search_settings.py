"""إعدادات البحث المتقدمة: أرقام تُطبَّق، وقواعد «تلقائي» من قياس حقيقي.

القاعدة التي تحرسها هذه الاختبارات: الافتراضي لا يغيّر سلوك أحد (100 صورة،
بلا حدّ زمني)، والتلقائي يتبع الجهاز لا العكس، والإعداد لا يتجاوز ألف صورة
مهما كُتب فيه.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

import tiles
from core import (
    SEARCH_BATCH_DEFAULT,
    SEARCH_BATCH_MAX,
    SEARCH_FAST_VERIFY_MS,
    SEARCH_SLOW_BUDGET_SECONDS,
    Library,
    auto_search_settings,
    resolve_search_settings,
)


def test_the_defaults_change_nothing_but_the_hundred(monkeypatch) -> None:
    """بلا قياس وبلا اختيار: 100 صورة، وبلا حدّ زمني، و24 نتيجة، والمصغرة."""
    settings = resolve_search_settings({})
    assert settings.batch == SEARCH_BATCH_DEFAULT == 100
    assert settings.budget_seconds == 0 and not settings.budget_on
    assert settings.results == 24
    assert settings.originals is False
    assert settings.batch_auto and settings.budget_auto


def test_a_fast_machine_gets_no_budget_and_the_full_batch() -> None:
    """جهاز يفتح المصغرة في 3 مللي: دفعة 100 وبلا حدّ زمني."""
    auto = auto_search_settings(3.0)
    assert auto.batch == 100
    assert auto.budget_seconds == 0


def test_a_slow_machine_gets_a_smaller_batch_and_a_budget() -> None:
    """جهاز بطيء: الدفعة تصغر (ثانية عمل) والحدّ الزمني يظهر."""
    auto = auto_search_settings(80.0)
    assert auto.batch == 25
    assert auto.budget_seconds == SEARCH_SLOW_BUDGET_SECONDS
    assert auto.batch_auto and auto.budget_auto


def test_the_auto_batch_never_exceeds_the_hundred_he_ordered() -> None:
    """التلقائي لا يتجاوز 100 مهما كان الجهاز سريعاً."""
    assert auto_search_settings(0.1).batch == 100
    assert auto_search_settings(0.0).batch == 100


def test_a_manual_batch_is_honoured_but_capped_at_a_thousand() -> None:
    """المستخدم يختار، لكن لا يصير «كلها» بزلة: السقف ألف."""
    assert resolve_search_settings({"search_batch": 250}).batch == 250
    assert resolve_search_settings({"search_batch": 99999}).batch == SEARCH_BATCH_MAX
    assert resolve_search_settings({"search_batch": 0}).batch == 1
    assert resolve_search_settings({"search_batch": "خربان"}).batch == SEARCH_BATCH_DEFAULT


def test_a_manual_budget_wins_and_zero_means_none() -> None:
    """الحدّ الزمني المكتوب يُطبَّق؛ والصفر يعني بلا حدّ."""
    assert resolve_search_settings({"search_budget": 5}).budget_seconds == 5
    assert resolve_search_settings({"search_budget": 0}).budget_on is False
    assert resolve_search_settings({"search_budget": 999999}).budget_seconds == 3600


def test_results_and_originals_are_read_from_the_saved_values() -> None:
    settings = resolve_search_settings({"search_results": 8, "search_originals": True})
    assert settings.results == 8
    assert settings.originals is True
    assert resolve_search_settings({"search_results": 100000}).results == 200


@pytest.fixture()
def library(tmp_path: Path):
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for seed in range(6):
        image = Image.new("RGB", (600, 400), (20 + seed * 20, 60, 90))
        image.save(tmp_path / "Data" / f"p{seed}.jpg", quality=90)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(10):
        pass
    index = tiles.TileIndex(lib)
    index.index_all()
    yield lib, index
    lib.close()


def test_the_device_measurement_reads_real_work(library) -> None:
    """القياس يفتح مصغرة وأصلاً فعلاً ويقيس سرعة المقارنة، لا درجة مصطنعة."""
    _lib, index = library
    measured = tiles.measure_device(index, photos=4)
    assert measured["photos"] == 4
    assert measured["thumb_ms"] > 0
    assert measured["original_ms"] > 0
    assert measured["rows_per_second"] > 0


def test_the_measurement_feeds_the_auto_numbers(library) -> None:
    """ما قِيس هو ما يحدّد الدفعة: الرقم لا يُخترع."""
    _lib, index = library
    measured = tiles.measure_device(index, photos=4)
    settings = resolve_search_settings({}, measured)
    assert 25 <= settings.batch <= 100
    assert settings.batch_auto and settings.budget_auto
    if measured["thumb_ms"] >= SEARCH_FAST_VERIFY_MS:
        assert settings.budget_seconds == SEARCH_SLOW_BUDGET_SECONDS
    else:
        assert settings.budget_seconds == 0
