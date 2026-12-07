"""بوابة واحدة: الاختبارات، ثم ruff، ثم mypy.

تُشغَّل من جذر المشروع بـ ``python check.py`` أو ``uv run python check.py``.
أي خطوة تفشل تُسمّى في آخر السطر، وكود الخروج غير صفري.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS: tuple[tuple[str, list[str]], ...] = (
    ("pytest", [sys.executable, "-m", "pytest", "-q"]),
    ("ruff", [sys.executable, "-m", "ruff", "check", "."]),
    ("mypy", [sys.executable, "-m", "mypy"]),
)


def main() -> int:
    failed: list[str] = []
    for name, command in STEPS:
        print(f"== {name}", flush=True)
        result = subprocess.run(command, cwd=ROOT, check=False)
        if result.returncode != 0:
            failed.append(name)
    if failed:
        print(f"فشل: {', '.join(failed)}")
        return 1
    print("نجح كل شيء: الاختبارات، ruff، mypy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
