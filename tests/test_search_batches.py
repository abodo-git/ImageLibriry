"""البحث يعمل دفعات: مئة صورة في المرة، ويقول كم فحص فعلاً، ويتوقف بلا خسارة.

القاعدة التي تحرسها هذه الاختبارات: ما هو مشتغل عليه في اللحظة محدود، والتقرير
يقول العدد الحقيقي، والإيقاف يُبقي ما تأكّد ويقول أين وقف.
"""

from __future__ import annotations

import time

import pytest
from PIL import Image, ImageDraw

import tiles
from core import Library
from ui.search_view import SearchView, coverage_text


def patterned(seed: int, size: tuple[int, int] = (600, 400)) -> Image.Image:
    """صورة بنية واضحة: خطوط ومربعات بإزاحات تختلف بالبذرة."""
    image = Image.new("RGB", size, (18 + seed * 7 % 60, 40, 90))
    draw = ImageDraw.Draw(image)
    width, height = size
    for index in range(6):
        left = (seed * 37 + index * 91) % width
        top = (seed * 53 + index * 67) % height
        draw.rectangle(
            [left, top, left + 60 + index * 20, top + 40 + index * 14],
            fill=((index * 40 + seed * 11) % 256, (index * 70) % 256, (200 - index * 20) % 256),
        )
    for index in range(0, width, 40 + seed * 3 % 30):
        draw.line([(index, 0), (width - index, height)], fill=(230, 210, 40), width=3)
    return image


@pytest.fixture()
def library(tmp_path):
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for seed in range(4):
        patterned(seed).save(tmp_path / "Data" / f"photo-{seed}.jpg", quality=92)
    lib = Library(root=tmp_path, scan_now=True)
    index = tiles.TileIndex(lib)
    index.index_all()
    yield lib, index
    lib.close()


def _crowd(index, query: Image.Image, count: int = 250) -> None:
    """يستبدل الفهرس بمرشحين كثيرين قريبين من الاستعلام، فيُقاس التقطيع عليهم."""
    value = tiles.dhash(query)
    db = index._db()
    with db:
        db.execute("DELETE FROM tiles")
        for step in range(count):
            db.execute(
                "INSERT INTO tiles(rel_path, level, pos, hash) VALUES(?, ?, ?, ?)",
                (f"crowd-{step:04d}.jpg", 0, 0, tiles.to_db(value ^ (1 << (step % 40)))),
            )


def test_verification_runs_in_batches_of_a_hundred(library) -> None:
    """لا يُشتغل على أكثر من مئة: التقرير يصل عند 100 و200، لا عند 250."""
    _lib, index = library
    query = patterned(2)
    _crowd(index, query)
    reported: list[int] = []

    def progress(phase, done, total):
        if phase == "verify":
            reported.append(done)

    stats: dict = {}
    index.search_many([query], progress=progress, stats=stats)
    assert stats["batch"] == 100
    assert stats["stopped"] is False
    assert stats["done"] == 250
    assert 100 in reported and 200 in reported
    assert reported == sorted(reported)
    assert reported[-1] == 250


def test_stopping_keeps_what_was_confirmed_and_says_where_it_stopped(library) -> None:
    """الإيقاف يعيد ما تأكّد، ويقول إنه توقف، ولا يرمي استثناء."""
    _lib, index = library
    query = patterned(2)
    calls = {"n": 0}

    def should_stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    stats: dict = {}
    found = index.search_many([query], should_stop=should_stop, stats=stats)
    assert isinstance(found, list)
    assert stats["stopped"] is True
    assert stats["checked"] >= 0
    assert stats["photos"] == 4
    assert stats["done"] < stats["photos"]


def test_the_closing_line_says_how_many_were_checked_out_of_how_many() -> None:
    """الجملة الختامية بالأرقام: لا «بحثت في المكتبة» وحدها."""
    text = coverage_text({"photos": 136, "checked": 24}, 136)
    assert "24" in text and "136" in text
    assert coverage_text({"photos": 0, "checked": 0}, 0) == ""


class FakePage:
    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        pass

    def pop_dialog(self) -> None:
        pass


def _view() -> SearchView:
    return SearchView(
        FakePage(),
        crop_path="",
        on_cancel=lambda: None,
        on_close=lambda: None,
        tile_builder=None,
        on_pick=None,
    )


def test_the_remaining_time_waits_for_a_measured_batch() -> None:
    """الوقت الباقي لا يُقال قبل دفعة كاملة وثانية قياس."""
    view = _view()
    view.progress("verify", 10, 400)
    assert view.detail.value == ""
    view._started = time.monotonic() - 2.0
    view._from = 0
    view.progress("verify", 120, 400)
    assert "بقي" in view.detail.value


def test_the_window_says_stopped_after_checking_x_of_y() -> None:
    """الإيقاف: العدد على الشاشة يطابق ما فُحص فعلاً."""
    view = _view()
    outcome = type("O", (), {"matches": []})()
    view.stopped_early(outcome, {"photos": 400, "checked": 120})
    assert "120" in view.status.value and "400" in view.status.value
    assert view.finished and view.cancelled
    assert view.bar.value == pytest.approx(0.3)


def test_the_bar_and_status_never_claim_a_countdown_without_a_rate() -> None:
    """بلا قياس: لا رقم للوقت الباقي في الشريط ولا في السطر."""
    view = _view()
    for done in (1, 2, 50):
        view.progress("verify", done, 4000)
        assert view.detail.value == ""
