"""قاعدة: السجل الممتلئ يقول إنه امتلأ، لا يصمت.

قيس قبل الإصلاح (10:12): عند بلوغ ``MAX_BYTES`` كان ``record`` يرجع بلا كتابة
(``size_after=262155`` كما هو، و``marker_in_file=False``)، و``TRUNCATED``
معرَّفة في الملف منذ أول يوم ولم تُكتب قطّ. فمن يفتح السجل يقرأ آخر سطر ولا
يعرف أن ما بعده لم يُكتب — وهو نفس عيب «رسالة لا تُقال»، في المكان الذي
يُقرأ فيه الأثر وحده.
"""

from __future__ import annotations

from pathlib import Path

import failure_log


def point_log_at(monkeypatch, path: Path) -> Path:
    monkeypatch.setenv(failure_log.ENV_VAR, str(path))
    return path


def test_a_full_log_says_once_that_it_is_full(tmp_path: Path, monkeypatch) -> None:
    path = point_log_at(monkeypatch, tmp_path / "failures.log")
    path.write_text("x" * (failure_log.MAX_BYTES + 10) + "\n", encoding="utf-8")

    failure_log.record("عملية", ValueError("بعد الحد"))
    text = path.read_text(encoding="utf-8")
    assert failure_log.TRUNCATED in text, "امتلأ السجل ولم يقل"

    # ومرة واحدة: كل فشل تالٍ لا يضيف سطراً جديداً، فلا ينمو الملف بلا حدّ.
    size = path.stat().st_size
    failure_log.record("عملية", ValueError("بعد الحد مرة أخرى"))
    assert path.stat().st_size == size
    assert path.read_text(encoding="utf-8").count(failure_log.TRUNCATED) == 1


def test_a_log_with_room_still_writes_the_failure(tmp_path: Path, monkeypatch) -> None:
    """الحارس لا يمنع الكتابة العادية."""
    path = point_log_at(monkeypatch, tmp_path / "failures.log")
    failure_log.record("عملية", ValueError("داخل الحد"))
    text = path.read_text(encoding="utf-8")
    assert "داخل الحد" in text
    assert failure_log.TRUNCATED not in text
