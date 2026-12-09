"""اختبار الأداء: سجل واحد يُرسَل، ومكتبة لا تُلمس.

القواعد المحروسة هنا: السجل يحمل البيئة مرة واحدة، وكل خطوة بزمنها وعددها،
والاستثناء يُسجَّل ولا يُسقط الجولة، والإيقاف يترك ما قِيس مكتوباً، والحجم
محدود، وفشل الكتابة نفسها لا يصل إلى الواجهة، والمكتبة تبقى كما هي بايتاً
بايت.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

import selftest
from core import Library


def build_library(root: Path) -> Library:
    (root / "Data").mkdir(parents=True, exist_ok=True)
    for index in range(4):
        image = Image.new("RGB", (600, 400), (40 + index * 30, 90, 160))
        ImageDraw.Draw(image).rectangle([20, 20, 300, 200], fill=(200, 60 + index, 60))
        image.save(root / "Data" / f"p{index}.jpg", quality=92)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(20):
        pass
    library.fill_missing_colours()
    return library


@pytest.fixture()
def library(tmp_path: Path):
    library = build_library(tmp_path / "lib")
    yield library
    library.close()


def snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """بصمة الشجرة: المسار، والحجم، والتاريخ، والتجزئة."""
    found: dict[str, tuple[int, int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            found[str(path)] = (
                path.stat().st_size,
                int(path.stat().st_mtime_ns),
                hashlib.sha256(path.read_bytes()).hexdigest()[:12],
            )
    return found


def run_test(library: Library, **kwargs) -> tuple[Path, str]:
    test = selftest.SelfTest(library, **kwargs)
    path = test.run()
    return path, path.read_text(encoding="utf-8")


def test_the_log_carries_the_environment_once_at_the_top(library, tmp_path: Path) -> None:
    path, text = run_test(library, log_path=tmp_path / "logs" / "selftest.log")
    assert path.exists()
    keys = (
        "app_version:",
        "python:",
        "flet:",
        "platform:",
        "dpi_awareness:",
        "monitors:",
        "cpu:",
        "ram_bytes:",
        "library_root:",
        "photos:",
    )
    for key in keys:
        assert key in text, key
    assert text.count("started:") == 1
    # البيئة في الأعلى: قبل أول خطوة
    assert text.index("python:") < text.index("step ")


def test_every_step_carries_its_time_and_its_count(library, tmp_path: Path) -> None:
    _path, text = run_test(library, log_path=tmp_path / "selftest.log")
    for name in ("open", "scan", "thumbnails", "search", "duplicates", "capture"):
        line = next(line for line in text.splitlines() if line.startswith(f"step {name}:"))
        assert " s count=" in line, line


def test_a_failing_step_is_recorded_and_the_run_continues(
    library, tmp_path: Path
) -> None:
    def broken(_library):
        raise RuntimeError("انفجرت الخطوة")

    steps = [("good", lambda lib: (1, "")), ("bad", broken), ("after", lambda lib: (2, ""))]
    test = selftest.SelfTest(
        library, log_path=tmp_path / "selftest.log", plan=steps
    )
    path = test.run()
    text = path.read_text(encoding="utf-8")
    assert "step good:" in text
    assert "step after:" in text, "الجولة توقفت عند أول استثناء"
    assert "error step bad:" in text
    assert "RuntimeError: انفجرت الخطوة" in text
    assert "Traceback" in text


def test_the_log_is_written_outside_the_library(library) -> None:
    path = selftest.default_log_path()
    assert not str(path).startswith(str(library.root))


def test_stopping_keeps_what_was_measured(library, tmp_path: Path) -> None:
    seen: list[str] = []

    def stop() -> bool:
        seen.append("asked")
        return len(seen) > 1

    steps = [("one", lambda lib: (1, "")), ("two", lambda lib: (1, ""))]
    test = selftest.SelfTest(
        library, log_path=tmp_path / "selftest.log", plan=steps, should_stop=stop
    )
    path = test.run()
    text = path.read_text(encoding="utf-8")
    assert "step one:" in text
    assert "step two:" not in text
    assert "stopped: yes" in text


def test_the_log_is_bounded(library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(selftest, "MAX_LOG_BYTES", 1200)
    steps = [(f"step{index}", lambda lib: (1, "x" * 200)) for index in range(20)]
    test = selftest.SelfTest(library, log_path=tmp_path / "selftest.log", plan=steps)
    path = test.run()
    assert path.stat().st_size <= 1200
    written = path.read_text(encoding="utf-8")
    assert "truncated" in written


def test_a_broken_log_file_does_not_raise(library, tmp_path: Path) -> None:
    # المسار مجلد لا ملف: الفتح يفشل، والفشل يُسجَّل ولا يصل إلى الواجهة.
    target = tmp_path / "a-directory"
    target.mkdir()
    test = selftest.SelfTest(library, log_path=target)
    path = test.run()  # لا استثناء
    assert path == target
    assert test.log_error, "فشل الكتابة لم يُسجَّل"


def test_the_library_is_untouched(library, tmp_path: Path) -> None:
    before = snapshot(library.root)
    run_test(library, log_path=tmp_path / "selftest.log")
    after = snapshot(library.root)
    assert before == after, "الاختبار غيّر شيئاً داخل المكتبة"
