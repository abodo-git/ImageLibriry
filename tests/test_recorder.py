"""السجل: يكتب ما حدث بالأرقام، ولا يُسقط البرنامج إذا فشل هو نفسه."""

from __future__ import annotations

from pathlib import Path

import capture
import recorder
import version


def test_the_environment_is_written_once_with_what_the_system_reported(
    tmp_path: Path,
) -> None:
    log = recorder.Recorder(tmp_path / "capture.log")
    log.environment(
        dpi_mode="system-aware",
        monitors=[capture.Monitor(0, 0, 1920, 1080, 1.25, True)],
    )
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert f"ImageLibrary {version.VERSION}" in text
    assert "dpi_awareness: system-aware" in text
    assert "w=1920 h=1080 scale=1.25" in text


def test_a_step_carries_what_it_worked_on_and_how_long(tmp_path: Path) -> None:
    log = recorder.Recorder(tmp_path / "capture.log")
    log.step("thumbnails", count=40, seconds=1.2345, ok=True)
    log.gap("press_to_overlay", 0.61)
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert "step: thumbnails count=40 seconds=1.234 ok" in text
    assert "gap: press_to_overlay seconds=0.610" in text


def test_an_exception_is_written_with_its_traceback(tmp_path: Path) -> None:
    log = recorder.Recorder(tmp_path / "capture.log")
    try:
        raise ValueError("no screen")
    except ValueError as error:
        log.exception("grab", error)
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert "exception: grab ValueError: no screen" in text
    assert "Traceback" in text


def test_a_broken_path_never_raises(tmp_path: Path) -> None:
    """السجل الذي يُسقط البرنامج أسوأ من سجل ناقص."""
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    log = recorder.Recorder(blocked / "capture.log")
    log.environment(dpi_mode="system-aware")
    log.step("open", ok=True)
    assert log.failed
    log.close()


def test_the_log_stops_at_its_limit_and_says_so(tmp_path: Path) -> None:
    log = recorder.Recorder(tmp_path / "capture.log", limit=200)
    for index in range(100):
        log.step(f"step-{index}", count=index)
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert log.truncated is True
    assert recorder.TRUNCATED in text
    assert len(text.encode("utf-8")) < 400


def test_the_closing_line_names_the_real_file_size(tmp_path) -> None:
    """الرقم في آخر سطر يطابق حجم الملف على القرص، وإلا شكّ من يقرأه في السجل."""
    import os

    import recorder as recorder_module

    log = recorder_module.Recorder(tmp_path / "capture.log")
    log.write("step: one ok")
    log.close()
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    last = text.strip().splitlines()[-1]
    assert last.startswith("log: written path=")
    printed = int(last.rsplit("bytes=", 1)[1])
    assert printed == os.stat(tmp_path / "capture.log").st_size


def test_no_carriage_returns_whatever_the_platform(tmp_path) -> None:
    """السجل بايت واحد لكل سطر: تحويل نهايات الأسطر يكذّب رقم الحجم على ويندوز."""
    import recorder as recorder_module

    log = recorder_module.Recorder(tmp_path / "capture.log")
    log.write("step: one ok")
    log.close()
    assert b"\r\n" not in (tmp_path / "capture.log").read_bytes()
