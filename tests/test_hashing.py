"""اختبارات التحقق الكامل من التكرار: الخيط، التقدّم، واختيار الصورة المحفوظة."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image

from core import Library
from hashing import DedupeScanner


@pytest.fixture(autouse=True)
def close_libraries(monkeypatch):
    opened: list[Library] = []
    original_init = Library.__init__

    def tracked(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Library, "__init__", tracked)
    yield
    for library in opened:
        library.close()


def noisy_image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.effect_noise((600, 400), 64).convert("RGB").save(path, "JPEG", quality=95)
    return path


def wait_until(predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_keeper_is_the_oldest_by_stored_date(tmp_path: Path) -> None:
    first = noisy_image(tmp_path / "Data" / "d" / "2026-01-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-03-01_101010.jpg"
    second.write_bytes(first.read_bytes())

    library = Library(root=tmp_path)
    newer = "d/2026-03-01_101010.jpg"
    older = "d/2026-01-01_101010.jpg"
    library.rename(library.entries.get(newer), "النسخة الأحدث")
    library.link_duplicates([newer, older])

    assert library.keeper_for([newer, older]) == older


def test_the_scanner_verifies_every_group_in_the_background(tmp_path: Path) -> None:
    pairs = []
    for index in range(2):
        first = noisy_image(tmp_path / "Data" / "d" / f"2026-01-0{index + 1}_101010.jpg")
        second = tmp_path / "Data" / "d" / f"2026-02-0{index + 1}_101010.jpg"
        second.write_bytes(first.read_bytes())
        pairs.append(
            [
                f"d/2026-01-0{index + 1}_101010.jpg",
                f"d/2026-02-0{index + 1}_101010.jpg",
            ]
        )

    library = Library(root=tmp_path)
    for pair in pairs:
        library.link_duplicates(pair)

    progress: list[tuple[int, int]] = []
    finished: list[dict] = []
    scanner = DedupeScanner(
        library,
        on_progress=lambda done, total: progress.append((done, total)),
        on_done=lambda results: finished.append(results),
    )
    try:
        scanner.start(library.duplicate_groups_live_paths())
        assert wait_until(lambda: len(finished) == 1)
    finally:
        scanner.stop()

    assert progress[-1] == (2, 2)
    assert all(verdict.ok and not verdict.problems for verdict in finished[0].values())
    assert len(finished[0]) == 2
