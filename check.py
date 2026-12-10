"""بوابة واحدة: الاختبارات، ثم ruff، ثم mypy.

تُشغَّل من جذر المشروع بـ ``python check.py`` أو ``uv run python check.py``.
أي خطوة تفشل تُسمّى في آخر السطر، وكود الخروج غير صفري.
"""

from __future__ import annotations

import contextlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS: tuple[tuple[str, list[str]], ...] = (
    # -rs: سجل التشغيل يسمّي ما تخطّاه وسببه، فلا يُعاد بناء الحكم بالحساب
    ("pytest", [sys.executable, "-m", "pytest", "-q", "-rs"]),
    ("ruff", [sys.executable, "-m", "ruff", "check", "."]),
    ("mypy", [sys.executable, "-m", "mypy"]),
    # نفس الفحص بعيون ويندوز: mypy يحلّل فرع المنصة التي يفحص لها، فما يمرّ على
    # لينكس قد يكون عطلاً على جهازه (fcntl مقابل msvcrt مثلاً).
    ("mypy-win32", [sys.executable, "-m", "mypy", "--platform", "win32"]),
)


def _configure_output() -> None:
    """كونسول ويندوز يفتح stdout بترميز cp1252، والعربية تُسقط العملية كلها."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        # نسخة نافذة بلا stdout حقيقي: لا شيء يُعاد ترميزه، والفحص يكمل
        # بمخرجاته كما هي - وفشل الترميز ليس فشلاً في الفحص.
        with contextlib.suppress(ValueError, OSError):
            reconfigure(encoding="utf-8", errors="replace")


def _say(text: str, fallback: str) -> None:
    """يطبع بالعربية إن أمكن، وإلا بسطر إنجليزي واضح بدل أن يسقط."""
    try:
        print(text)
    except UnicodeEncodeError:
        print(fallback)


def main() -> int:
    _configure_output()
    failed: list[str] = []
    for name, command in STEPS:
        print(f"== {name}", flush=True)
        result = subprocess.run(command, cwd=ROOT, check=False)
        if result.returncode != 0:
            failed.append(name)
    if failed:
        _say(f"فشل: {', '.join(failed)}", f"FAILED: {', '.join(failed)}")
        return 1
    _say(
        "نجح كل شيء: الاختبارات، ruff، mypy. "
        "الأرقام في نصوص الواجهة لاتينية (0-9) في كل عدّ وتاريخ، والأرقام "
        "الهندية (٠-٩) ممنوعة، ويحرسها اختبار.",
        "OK: tests, ruff, mypy. UI numbers are ASCII digits (0-9).",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
