"""قاعدة: دالة خاصة لا يناديها أحد طريق مسدود — تُعدّ لا تُتذكّر.

قيس (11:03): ثلاثة مواضع في البرنامج تعرّف دالة خاصة لا مرجع لها في الشجرة
كلها: ``_clamp`` في `ui/base.py` (إعلان ``NotImplementedError`` لم يُنفَّذ ولم
يُندَب)، و``_detail_fit_size`` في `ui/detail.py` (منطقها مكتوب في مكانها داخل
``_detail_viewport``)، و``_stop_batch`` في `ui/library.py` (اسم ثانٍ لـ
``stop_progress`` لا يناديه أحد).
وهي من صنف الثابت غير المقروء (قرار 47): وعدٌ أو طريقٌ يوهم القارئ أنه
مستعمل، فيُصلح الخطأ في المكان الخطأ.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# إعفاءات بأسبابها: دالة تُندَب باسمها من نصّ (getattr) فلا يراها العدّ.
EXEMPT: dict[str, str] = {}


def program_files() -> list[Path]:
    files = [ROOT / "core.py", ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]
    files += sorted(
        path for path in ROOT.glob("*.py") if path.name not in ("core.py", "main.py")
    )
    return files


def private_defs(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
            if name.startswith("_") and not name.startswith("__"):
                names.append(name)
    return names


WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def unused_helpers(texts: dict[Path, str]) -> list[str]:
    """الدوال الخاصة التي لا مرجع لها: عدٌّ واحد على نصّ الشجرة كله.

    العدّ كان يعيد التعبير النمطي على كل ملف لكل اسم، فاستغرق تسع عشرة ثانية
    في الحارس — وهو زمن لا يُدفع في كل تشغيل. الآن مرور واحد يعدّ الأسماء.
    """
    counts: dict[str, int] = {}
    for text in texts.values():
        for word in WORD.findall(text):
            counts[word] = counts.get(word, 0) + 1
    defined: dict[str, Path] = {}
    for path, text in texts.items():
        if path.name.startswith("test_"):
            continue
        for name in private_defs(ast.parse(text)):
            defined.setdefault(name, path)
    return [
        f"{where.name} {name}"
        for name, where in defined.items()
        if counts.get(name, 0) <= 1  # تعريفه وحده
    ]


def all_texts() -> dict[Path, str]:
    files = program_files() + sorted((ROOT / "tests").glob("*.py"))
    return {path: path.read_text(encoding="utf-8") for path in files}


def test_the_guard_catches_a_helper_nobody_calls() -> None:
    """الضابط: دالة بلا نداء تسقط، ومندوبة تمرّ."""
    planted = {
        Path("ui/theme.py"): "class A:\n    def _dead(self):\n        pass\n",
        Path("ui/other.py"): "x = 1\n",
    }
    assert unused_helpers(planted) == ["theme.py _dead"]
    called = {
        Path("ui/theme.py"): "class A:\n    def _used(self):\n        pass\n",
        Path("ui/other.py"): "self._used()\n",
    }
    assert unused_helpers(called) == []


def test_the_guard_reads_the_program() -> None:
    files = program_files()
    assert len(files) >= 12, len(files)
    names = {
        name
        for path in files
        for name in private_defs(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert "_show_library" in names and "_trash_dialog" in names


def test_no_private_helper_is_defined_and_never_used() -> None:
    offenders = [
        entry for entry in unused_helpers(all_texts()) if entry.split()[-1] not in EXEMPT
    ]
    assert not offenders, "دالة خاصة لا يناديها أحد: " + "، ".join(offenders)


def test_every_exemption_has_a_reason() -> None:
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"
