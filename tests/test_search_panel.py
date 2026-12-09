"""لوحة الإعدادات المتقدمة: تُفتح، تحفظ، تقول أيّ حدّ نافذ، وتقيس الجهاز بصدق.

القاعدة التي تحرسها هذه الاختبارات: كل ما يراه المستخدم كلام يُفهم بالأرقام
اللاتينية، ولا شيء سارٍ بصمت، والوقت المحدّد يفوز على الدفعة ويقول إنه هو الذي
أوقف البحث.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import capture
import tiles
from core import (
    SearchSettings,
    load_search_settings,
    save_search_settings,
)
from ui.search_view import SearchView, batch_note_text, in_force_text, measure_text


@pytest.fixture()
def index(tmp_path: Path):
    from PIL import Image

    from core import Library

    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for seed in range(4):
        image = Image.new("RGB", (600, 400), (20 + seed * 30, 60, 90))
        image.save(tmp_path / "Data" / f"p{seed}.jpg", quality=90)
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(10):
        pass
    tile_index = tiles.TileIndex(library)
    tile_index.index_all()
    yield tile_index
    library.close()


class FakePage:
    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        pass

    def pop_dialog(self) -> None:
        pass


def _view(settings: SearchSettings | None = None, on_settings=None) -> SearchView:
    return SearchView(
        FakePage(),
        crop_path="",
        on_cancel=lambda: None,
        on_close=lambda: None,
        tile_builder=None,
        on_pick=None,
        settings=settings,
        on_settings=on_settings,
        measure=None,
    )


def test_the_panel_opens_and_returns_to_the_search() -> None:
    """زر واحد يبدّل محتوى الحوار، ولا يتراكم حوار، ولا يتكرر زر الرجوع."""
    view = _view(SearchSettings(batch=100, budget_seconds=0, results=24, originals=False))
    body = view.container.content
    view._open_advanced()
    assert view.container.content is not body
    assert view.dialog.actions == []
    row = view.container.content.controls[-1]
    assert row.controls == [view.save_button, view.back]
    view._close_advanced()
    assert view.container.content is body
    assert view.dialog.actions == [view.button, view.advanced]


def test_the_batch_note_names_the_ceiling_instead_of_cutting_it_silently() -> None:
    """فوق الألف يقول إن الحد الأقصى 1000، وفوق المئة يحذر، وتحته يسكت."""
    assert batch_note_text(400).find("400") >= 0
    assert "المئة" in batch_note_text(400) and "الأجهزة الضعيفة" in batch_note_text(400)
    above = batch_note_text(5000)
    assert "1000" in above and "5000" not in above
    assert batch_note_text(0) != ""
    assert batch_note_text(80) == "" and batch_note_text(100) == ""


def test_saving_sends_the_choice_and_the_line_says_what_is_in_force() -> None:
    """الحفظ يرسل ما اختاره المستخدم، والسطر يقول أيّ حدّ نافذ الآن."""
    saved: list[dict] = []

    def on_settings(values):
        if values:
            saved.append(values)
            return SearchSettings(
                batch=int(values["search_batch"]),
                budget_seconds=int(values["search_budget"]),
                results=int(values["search_results"]),
                originals=bool(values["search_originals"]),
                batch_auto=False,
                budget_auto=False,
            )
        return None

    view = _view(
        SearchSettings(batch=100, budget_seconds=0, results=24, originals=False),
        on_settings=on_settings,
    )
    view._open_advanced()
    view.batch_auto.value = False
    view.batch_field.value = "250"
    view.budget_auto.value = False
    view.budget_field.value = "15"
    view.results_field.value = "8"
    view.originals.value = True
    view._on_save(None)
    assert saved == [
        {
            "search_batch": 250,
            "search_budget": 15,
            "search_results": 8,
            "search_originals": True,
        }
    ]
    assert "250" in view.in_force.value
    assert "15" in view.in_force.value
    assert "الأصل" in view.in_force.value


def test_above_a_hundred_the_panel_says_in_words_what_will_happen() -> None:
    """التحذير كلام عادي: سيفتح هذا العدد في المرة الواحدة."""
    view = _view(SearchSettings(batch=100, budget_seconds=0, results=24, originals=False))
    view._open_advanced()
    view.batch_auto.value = False
    view.batch_field.value = "400"
    view._on_batch_number(None)
    assert "400" in view.batch_note.value
    view.batch_field.value = "80"
    view._on_batch_number(None)
    assert view.batch_note.value == ""


def test_a_fast_machine_does_not_read_as_zero_milliseconds() -> None:
    """زمن صغير حقيقي لا يُعرض «0.0»: الرقم إما حقيقي أو لا يُقال."""
    settings = SearchSettings(batch=100, budget_seconds=0, results=24, originals=False)
    text = measure_text(
        {"photos": 20, "thumb_ms": 0.04, "original_ms": 0.6, "rows_per_second": 9000000.0},
        settings,
    )
    assert "0.04" in text and "0.60" in text
    assert "0.0 مللي" not in text


def test_the_line_says_which_limit_is_in_force() -> None:
    """سطر واحد: الدفعة، وهل هناك حدّ زمني، وهل التحقق من الأصل."""
    fast = SearchSettings(batch=100, budget_seconds=0, results=24, originals=False)
    slow = SearchSettings(batch=25, budget_seconds=20, results=24, originals=True)
    assert "100" in in_force_text(fast) and "بلا حدّ زمني" in in_force_text(fast)
    assert "25" in in_force_text(slow) and "20" in in_force_text(slow)
    assert "الأصل" in in_force_text(slow)


def test_the_measurement_readout_gives_numbers_and_a_reason() -> None:
    """ما قِيس يُقال بالأرقام، والسبب بكلام عادي، بلا أسماء داخلية."""
    measured = {"photos": 20, "thumb_ms": 3.0, "original_ms": 40.0, "rows_per_second": 2400000.0}
    settings = SearchSettings(batch=100, budget_seconds=0, results=24, originals=False)
    text = measure_text(measured, settings)
    assert "3.0" in text and "40.0" in text
    assert "100" in text
    for banned in ("bit", "بت", "VERIFY", "MATCH_BITS", "thumb_ms"):
        assert banned not in text
    slow = measure_text(
        {"photos": 20, "thumb_ms": 80.0, "original_ms": 400.0, "rows_per_second": 90000.0},
        SearchSettings(batch=25, budget_seconds=20, results=24, originals=False),
    )
    assert "20" in slow and "أبطأ" in slow


def test_settings_persist_and_come_back(tmp_path: Path) -> None:
    """ما حُفظ يعود كما هو بعد إعادة التشغيل، وما لا يُقرأ يعود إلى الافتراضي."""
    file = tmp_path / "settings.json"
    save_search_settings({"search_batch": 250, "search_results": 8}, path=file)
    settings = load_search_settings(path=file)
    assert settings.batch == 250 and settings.results == 8
    save_search_settings({"search_batch": "خربان"}, path=file)
    assert load_search_settings(path=file).batch == 100


def test_the_window_says_the_time_ended_the_search() -> None:
    """نهاية الوقت تُقال بكلمة مختلفة عن إيقاف المستخدم، وبالعدد نفسه."""
    view = _view()
    outcome = type("O", (), {"matches": []})()
    view.stopped_early(outcome, {"photos": 400, "checked": 60}, by_time=True)
    assert "الوقت" in view.status.value
    assert "60" in view.status.value and "400" in view.status.value


def test_the_time_budget_ends_the_search_and_says_it_was_the_time() -> None:
    """الوقت المحدّد يفوز على الدفعة: بعد انتهائه يطلب الإيقاف ويقول إنه هو السبب."""
    from test_capture_flow import NOISY

    class RecordingIndex:
        def __init__(self) -> None:
            self.before = None
            self.after = None

        def photos(self) -> int:
            return 3

        def search_many(
            self,
            _regions,
            *,
            limit=24,
            verify_batch=100,
            originals=False,
            progress=None,
            should_stop=None,
            stats=None,
        ):
            self.before = should_stop()
            time.sleep(0.05)
            self.after = should_stop()
            if stats is not None:
                stats.update(rows=1, queries=1, candidates=0, photos=3, verified=0)
            return []

    index = RecordingIndex()
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    stats: dict = {}
    capture.capture_and_search(
        layout,
        capture.Rect(100, 100, 300, 200),
        index,
        grabber=lambda _r: NOISY,
        budget_seconds=0.02,
        stats=stats,
    )
    assert index.before is False
    assert index.after is True
    assert stats["stopped_by"] == "time"


def test_the_panel_opens_after_the_search_has_ended() -> None:
    """بعد نتيجة، زر «إعدادات متقدمة» يفتح اللوحة: كان معطّلاً في هذه الحالة."""
    view = _view(SearchSettings(batch=100, budget_seconds=0, results=24, originals=False))
    outcome = type("O", (), {"matches": []})()
    view.found(outcome, 10, {"photos": 10, "checked": 10})
    body = view.container.content
    view._open_advanced()
    assert view.container.content is not body
    assert view.dialog.actions == []
    view._close_advanced()
    assert view.container.content is body
    assert view.dialog.actions == [view.button, view.advanced]


def test_the_panel_opens_after_a_no_result_message() -> None:
    """ولا نتيجة أيضاً: الرسالة تنهي البحث، واللوحة تبقى متاحة."""
    view = _view(SearchSettings(batch=100, budget_seconds=0, results=24, originals=False))
    view.message("لم أجد هذه المنطقة في المكتبة.", 10, {"photos": 10, "checked": 10})
    body = view.container.content
    view._open_advanced()
    assert view.container.content is not body
