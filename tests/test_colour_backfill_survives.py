"""حساب البصمات الخلفي يكمل بعد صورة تفشل: الحلقة كانت بلا حارس إطلاقاً.

هذا هو العيب الذي كشفه المسح الثاني: الحلقة الأولى من نوعها في هذا المستودع
التي لا `try` فيها أصلاً، فلم يرها مسحٌ كان يصنّف الحلقات التي فيها `try`
وحدها. وخطأ واحد في صورة واحدة (قفل فهرس، أو ملف يُسحب في أثناء الحساب)
كان يُسقط حساب بصمات المكتبة كلها.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

import core
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def make_library(tmp_path: Path, count: int = 3) -> Library:
    for index in range(count):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg",
            color=(index * 70 % 255, 20, 30),
        )
    library = Library(root=tmp_path)
    library.scan()
    library.conn.execute("UPDATE items SET colour = NULL")
    library.conn.commit()
    return library


def test_one_photo_that_raises_does_not_abort_the_backfill(
    tmp_path: Path, monkeypatch
) -> None:
    library = make_library(tmp_path, count=3)
    victim = sorted(entry.rel_path for entry in library.all_entries())[1]
    real = core.colour_signature_with_reason
    hits = {"count": 0}

    def flaky(path, grid):
        if Path(path).name.startswith("2026-01-02"):
            hits["count"] += 1
            raise RuntimeError("عطل غير متوقع في القارئ")
        return real(path, grid)

    monkeypatch.setattr(core, "colour_signature_with_reason", flaky)
    filled = library.fill_missing_colours()

    assert hits["count"] >= 1, hits
    assert filled == 2, filled
    # الصفّ الفاشل يُسمّى بسبب في السجل، والآخران لهما بصمة.
    assert victim in library.colour_failure_map(), library.colour_failure_map()
    rows = {
        row["rel_path"]: row["colour"]
        for row in library.conn.execute("SELECT rel_path, colour FROM items")
    }
    assert rows[victim] is None
    assert sum(1 for value in rows.values() if value is not None) == 2
    library.close()


def test_a_locked_index_is_not_recorded_as_a_permanent_colour_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """قفل عابر يترك الصفّ بلا بصمة ولا يُسجَّل عطلاً دائماً."""
    library = make_library(tmp_path, count=2)
    real = core.colour_signature_with_reason
    hits = {"count": 0}

    def locked(path, grid):
        if Path(path).name.startswith("2026-01-01"):
            hits["count"] += 1
            raise sqlite3.OperationalError("database is locked")
        return real(path, grid)

    monkeypatch.setattr(core, "colour_signature_with_reason", locked)
    filled = library.fill_missing_colours()

    assert hits["count"] >= 1, hits
    assert filled == 1, filled
    # القفل العابر لا يُسجَّل فشلاً دائماً: الصفّ يبقى بلا بصمة ويُعاد تلقائياً.
    assert library.colour_failure_map() == {}, "قفل عابر سُجّل فشلاً دائماً"
    library.close()
