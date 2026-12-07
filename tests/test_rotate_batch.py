"""قاعدة: تدوير مجموعة صور يعمل في الخلف بعدّ وإيقاف، ورسالة تقول ما جرى.

قيست العلّة قبل الإصلاح على صور 1200×900: ``rotate_entry`` وسيط 25ms للصورة
(p95 29ms)، فمئة صورة = 2.5 ثانية، وخمسمئة = 12.5، وألفان = 50 ثانية. والحلقة
كانت في خيط الواجهة: شاشة ساكنة بلا عدّ ولا إيقاف، وبلا ``try/except``، فاستثناء
واحد يقطع الباقي بصمت ويترك نصف المجموعة مدوّراً ولا يقول أيّها.

التدوير يُحفظ في الفهرس ولا يُعاد ترميز الملف، فالعلّة هي النافذة المتجمّدة
ونصف المجموعة الصامت، لا البكسل.
"""

from __future__ import annotations

import threading
from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library, photo_count


def make_image(path: Path, color=(30, 60, 90), size=(400, 300)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class FakePage:
    """أقل صفحة تكفي: حوارات متتبَّعة، وخيط يُنفَّذ في مكانه."""

    def __init__(self) -> None:
        self.title = ""
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = type(
            "W",
            (),
            {"width": 1200, "height": 850, "min_width": 920, "min_height": 640},
        )()
        self.services = type("S", (), {})()
        self.dialogs: list[ft.Control] = []
        self.titles: list[str] = []
        self.added = None

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        title = getattr(dialog, "title", None)
        self.titles.append(getattr(title, "value", "") or "")
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None

    def run_thread(self, handler, *args, **kwargs):
        handler(*args, **kwargs)


class ThreadedPage(FakePage):
    """صفحة لها خيط حقيقي، لنفحص على أي خيط يجري العمل."""

    def __init__(self) -> None:
        super().__init__()
        self.worker_threads: list[str] = []

    def run_thread(self, handler, *args, **kwargs):
        def run() -> None:
            self.worker_threads.append(threading.current_thread().name)
            handler(*args, **kwargs)

        thread = threading.Thread(target=run, name="batch-worker")
        thread.start()
        thread.join()


def three_photos(tmp_path: Path) -> Library:
    for index in range(3):
        make_image(
            tmp_path / "Data" / "d" / f"2026-11-0{index + 1}_090000.jpg",
        )
    return Library(root=tmp_path, scan_now=True)


def test_rotate_entries_reports_every_photo_and_turns_them_all(tmp_path: Path) -> None:
    library = three_photos(tmp_path)
    try:
        entries = library.all_entries()
        seen: list[tuple[int, int, str]] = []

        report = library.rotate_entries(
            entries, progress=lambda done, total, label: seen.append((done, total, label))
        )

        assert [done for done, _total, _label in seen] == [0, 1, 2]
        assert {total for _done, total, _label in seen} == {3}
        assert [label for _done, _total, label in seen] == [e.name for e in entries]
        assert (report.rotated, report.failed, report.planned) == (3, 0, 3)
        assert report.cancelled is False
        assert report.done == entries
        assert [entry.rotate for entry in entries] == [1, 1, 1]
    finally:
        library.close()


def test_rotate_entries_stops_between_photos_and_keeps_what_it_did(
    tmp_path: Path,
) -> None:
    library = three_photos(tmp_path)
    try:
        entries = library.all_entries()
        calls: list[str] = []

        def should_stop() -> bool:
            calls.append("ask")
            return len(calls) > 1  # بعد الصورة الأولى

        report = library.rotate_entries(entries, should_stop=should_stop)

        assert report.cancelled is True
        assert report.rotated == 1
        assert report.done == [entries[0]]
        # ما دُوّر بقي مدوّراً، وما لم يُدوّر لم يُمسّ
        assert [entry.rotate for entry in entries] == [1, 0, 0]
    finally:
        library.close()


def test_rotate_entries_keeps_going_after_one_failure(tmp_path: Path) -> None:
    library = three_photos(tmp_path)
    try:
        entries = library.all_entries()
        real = library.rotate_entry

        def flaky(entry, steps: int = 1):
            if entry is entries[1]:
                raise OSError(28, "No space left on device")
            return real(entry, steps)

        library.rotate_entry = flaky  # type: ignore[method-assign]
        report = library.rotate_entries(entries)

        assert (report.rotated, report.failed, report.planned) == (2, 1, 3)
        assert report.failure_name == entries[1].name
        assert report.failure
        assert report.done == [entries[0], entries[2]]
        assert [entry.rotate for entry in entries] == [1, 0, 1]
    finally:
        library.close()


def test_batch_rotate_shows_a_counted_dialog_and_says_what_it_did(
    tmp_path: Path,
) -> None:
    library = three_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[2])

        instance._batch_rotate(None)

        assert "تدوير المحدد" in page.titles
        assert page.dialogs[-1].content.value == f"دُوّرت {photo_count(2)}"
        assert [entry.rotate for entry in entries] == [1, 0, 1]
    finally:
        instance.thumbs.stop()
        library.close()


def test_batch_rotate_runs_on_a_worker_not_the_ui_thread(tmp_path: Path) -> None:
    """الحارس الذي له أسنان: نفحص الخيط الذي يدوّر، لا الحوار الذي يظهر."""
    library = three_photos(tmp_path)
    page = ThreadedPage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        for entry in entries:
            instance._on_card_click(entry)

        threads: list[str] = []
        real = library.rotate_entry

        def watched(entry, steps: int = 1):
            threads.append(threading.current_thread().name)
            return real(entry, steps)

        library.rotate_entry = watched  # type: ignore[method-assign]
        instance._batch_rotate(None)

        # كل تدوير جرى خارج خيط الواجهة، والعمل مرّ بـ run_thread
        assert page.worker_threads
        assert threads
        assert set(threads) == {"batch-worker"}
        assert threading.main_thread().name not in threads
        assert [entry.rotate for entry in entries] == [1, 1, 1]
    finally:
        instance.thumbs.stop()
        library.close()


def test_batch_rotate_says_which_photo_failed_and_that_the_rest_rotated(
    tmp_path: Path,
) -> None:
    library = three_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        for entry in entries:
            instance._on_card_click(entry)

        real = library.rotate_entry

        def flaky(entry, steps: int = 1):
            if entry is entries[1]:
                raise OSError(28, "No space left on device")
            return real(entry, steps)

        library.rotate_entry = flaky  # type: ignore[method-assign]
        instance._batch_rotate(None)

        message = page.dialogs[-1].content.value
        assert f"دُوّرت {photo_count(2)}" in message
        assert entries[1].name in message
        assert "تعذّر" in message
        assert [entry.rotate for entry in entries] == [1, 0, 1]
    finally:
        instance.thumbs.stop()
        library.close()
