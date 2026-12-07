"""التحقق الكامل من التكرار: يمكن إيقافه، ويقول ما فحصه وما لم يفحصه.

قراءة كل صورة بكاملها تطول في مكتبة كبيرة. كان الحوار نافذة مفتوحة بلا زر
إيقاف ولا مخرج، وإن أُوقف الفحص لأي سبب بقي الحوار معلّقاً بلا نتيجة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from test_ui_flows import FakePage, make_image

import main as app_module
from core import GroupVerdict, Library
from hashing import DedupeScanner


class FakeLibrary:
    """مكتبة وهمية: تفحص بسرعة، وتُظهر أن الإيقاف يوقف فعلاً."""

    def __init__(self) -> None:
        self.checked: list[list[str]] = []

    def verify_duplicate_group(self, group: list[str]) -> GroupVerdict:
        self.checked.append(list(group))
        return GroupVerdict(ok=True)

    def close_thread_connection(self) -> None:
        pass


def test_the_scanner_stops_when_asked_and_reports_what_it_checked() -> None:
    library = FakeLibrary()
    done: list[dict] = []
    groups = [["a.jpg", "b.jpg"], ["c.jpg", "d.jpg"], ["e.jpg", "f.jpg"]]
    scanner = DedupeScanner(
        library,  # type: ignore[arg-type]
        on_done=lambda results: done.append(results),
        should_stop=lambda: len(library.checked) >= 1,
    )
    scanner.start(groups)
    scanner._thread.join(timeout=5)  # type: ignore[union-attr]

    assert scanner.stopped is True
    assert len(library.checked) == 1
    # النتيجة تُعلَن دائماً، وإلا بقي الحوار معلّقاً بلا كلمة
    assert len(done) == 1
    assert len(done[0]) == 1


def test_the_check_dialog_offers_a_way_out(tmp_path: Path, monkeypatch) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    library.duplicate_groups_live_paths = lambda: [["a.jpg", "b.jpg"]]  # type: ignore[method-assign]
    # لا نُشغّل الفحص: نريد الحوار كما يراه المستخدم أثناء العمل
    monkeypatch.setattr(DedupeScanner, "start", lambda self, groups: None)

    instance._dedupe_scan()

    dialog = page.dialogs[-1]
    assert isinstance(dialog, ft.AlertDialog)
    labels = [getattr(action, "content", "") for action in dialog.actions]
    assert "إيقاف" in labels
    instance.thumbs.stop()
    library.close()
