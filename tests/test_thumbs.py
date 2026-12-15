"""اختبارات عامل المصغرات: أولوية الصفحة المعروضة، والاستكمال، والفشل."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image

from core import Library
from thumbs import ThumbWorker


@pytest.fixture(autouse=True)
def close_libraries(monkeypatch):
    """يغلق كل اتصال فتحه الاختبار حتى لا يبقى خيط يكتب في فهرس مقفول."""
    opened: list[Library] = []
    original_init = Library.__init__

    def tracked(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Library, "__init__", tracked)
    yield
    for library in opened:
        library.close()


def make_image(path: Path, size=(800, 600), color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def make_library(tmp_path: Path, count: int) -> Library:
    for index in range(count):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg",
            color=(index * 15, 40, 60),
        )
    return Library(root=tmp_path)


def wait_until(predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_the_visible_page_jumps_the_queue(tmp_path: Path) -> None:
    library = make_library(tmp_path, 5)
    backlog = library.next_missing_thumbs(50)
    visible = backlog[-1]
    made: list[str] = []
    worker = ThumbWorker(library, on_ready=lambda entry: made.append(entry.rel_path))
    try:
        worker.request(library.entries.get(visible))
        assert wait_until(lambda: bool(made))
        assert made[0] == visible
    finally:
        worker.stop()


def test_the_backlog_finishes_and_restart_does_not_begin_again(tmp_path: Path) -> None:
    library = make_library(tmp_path, 4)
    first = ThumbWorker(library)
    try:
        first.start()
        assert wait_until(lambda: library.summary_counts()["pending"] == 0)
    finally:
        first.stop()

    # التقدّم في الفهرس نفسه: لا مؤشر منفصل يمكن أن يبدأ من جديد
    assert library.next_missing_thumbs(50) == []
    second = ThumbWorker(library)
    second.start()
    time.sleep(0.15)
    second.stop()
    assert second.made == 0


def test_a_broken_image_is_recorded_and_not_retried(tmp_path: Path) -> None:
    broken = make_image(
        tmp_path / "Data" / "d" / "2026-02-01_030405.jpg", color=(90, 10, 10)
    )
    library = make_library(tmp_path, 2)
    broken.write_bytes(b"not an image at all")

    worker = ThumbWorker(library)
    try:
        worker.start()
        assert wait_until(lambda: worker.failed >= 1)
    finally:
        worker.stop()

    rel_path = "d/2026-02-01_030405.jpg"
    assert rel_path not in library.next_missing_thumbs(50)
    rows = library.conn.execute(
        "SELECT error FROM thumb_failures WHERE rel_path = ?", (rel_path,)
    ).fetchall()
    assert len(rows) == 1 and rows[0]["error"]

    # بعد مسح السجلات تعود المحاولة ممكنة
    assert library.clear_thumb_failures() == 1
    assert rel_path in library.next_missing_thumbs(50)


def test_stop_ends_the_worker_thread(tmp_path: Path) -> None:
    library = make_library(tmp_path, 1)
    worker = ThumbWorker(library)
    worker.start()
    worker.stop()
    assert worker._thread is None
    assert wait_until(lambda: library.summary_counts()["pending"] == 0)
