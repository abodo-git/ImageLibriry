"""سجل الفشل: كل فشل على الشاشة يترك سطراً يُقرأ وحده، ولا يُسقط البرنامج.

قاعدة: الجملة العامة التي يراها صاحب المكتبة («خطأ غير متوقع») لا تُترك بلا
تفصيل في مكان ما، وإلا صارت الجملة العامة مكاناً يختفي فيه العطل.
"""

from __future__ import annotations

import errno
from pathlib import Path

import failure_log
from ui import base as base_module


def point_log_at(monkeypatch, path: Path) -> Path:
    monkeypatch.setenv(failure_log.ENV_VAR, str(path))
    return path


def test_a_screen_failure_leaves_one_line_that_stands_alone(
    tmp_path: Path, monkeypatch
) -> None:
    path = point_log_at(monkeypatch, tmp_path / "logs" / "failures.log")

    said = base_module.failure_text(
        "فتح القص", OSError(errno.EACCES, "Permission denied"), "صورة.jpg"
    )
    assert "صلاحية" in said

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, lines
    line = lines[0]
    # السطر وحده يقول: متى، وأي نوع، وأي عملية، وأي ملف، وما قاله النظام
    # النوع كما رفعه بايثون لا كما كتبناه: EACCES ترفعه PermissionError،
    # وهو ما يبحث عنه من يقرأ السجل.
    assert "PermissionError" in line
    assert "Permission denied" in line
    assert "فتح القص" in line
    assert "صورة.jpg" in line


def test_every_screen_failure_goes_through_the_log(monkeypatch) -> None:
    """الدليل على الوصل: الشاشة والسجل من نداء واحد."""
    calls: list[tuple[str, object, str]] = []
    monkeypatch.setattr(
        failure_log,
        "record",
        lambda action, error, name="", detail="": calls.append((action, error, name)),
    )
    error = ValueError("boom")
    base_module.failure_text("حذف التصنيف", error)
    assert calls == [("حذف التصنيف", error, "")]


def test_the_log_never_raises_when_it_cannot_write(tmp_path: Path, monkeypatch) -> None:
    """فشل الكتابة يُنسى: لا يضيف فشلاً إلى فشل ولا يصل إلى الشاشة."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    point_log_at(monkeypatch, blocker / "failures.log")

    failure_log.record("فحص المكتبة", OSError(errno.ENOSPC, "No space left on device"))
    assert blocker.is_file()


def test_the_log_stops_at_its_limit(tmp_path: Path, monkeypatch) -> None:
    path = point_log_at(monkeypatch, tmp_path / "failures.log")
    monkeypatch.setattr(failure_log, "MAX_BYTES", 120)

    for index in range(20):
        failure_log.record("عملية", ValueError(f"سبب طويل رقم {index} " + "x" * 40))
    size = path.stat().st_size
    assert size <= 400, size
    failure_log.record("عملية", ValueError("بعد الحد"))
    assert path.stat().st_size == size


def test_the_path_can_be_redirected_from_the_environment(
    tmp_path: Path, monkeypatch
) -> None:
    """قاعدة الهاندوفر: ما يكتبه البرنامج للتشخيص يُوجَّه من بيئة الاختبار."""
    target = tmp_path / "elsewhere" / "failures.log"
    monkeypatch.setenv(failure_log.ENV_VAR, str(target))
    assert failure_log.log_path() == target
