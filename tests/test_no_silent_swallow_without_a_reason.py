"""قاعدة: ابتلاع بلا سبب لا يبقى — والسبب مكانه عند الابتلاع أو في توثيق الدالة.

القاعدة مكتوبة في `docs/handover.md` منذ أول يوم، ولا حارس لها: قيس (11:29) أن
في البرنامج 19 معالجاً صامتاً (جسمه ``pass``/``return`` وحده) بلا تعليق عند
المعالج؛ قرئت مواضعها فكانت أسبابها في توثيق دوالها أو في قيمة تعيدها — إلا
اثنين: ``EntryMap.get`` و``AspectCache.aspect``، فكُتب لهما سطر توثيق.
والحارس يطلب لكل معالج صامت سبباً في أحد المكانين، وإلا سمّاه بملفه وسطره.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# إعفاءات بأسبابها.
EXEMPT: dict[str, str] = {}

SILENT = (ast.Pass, ast.Return, ast.Continue, ast.Break)


def program_files() -> list[Path]:
    files = [ROOT / "core.py", ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]
    files += sorted(
        path for path in ROOT.glob("*.py") if path.name not in ("core.py", "main.py")
    )
    return files


def unexplained(text: str) -> list[tuple[int, str]]:
    """(السطر، اسم الدالة) لكل معالج صامت بلا سبب في المكانين."""
    lines = text.splitlines()
    found: list[tuple[int, str]] = []
    tree = ast.parse(text)

    class Visit(ast.NodeVisitor):
        def __init__(self) -> None:
            self.stack: list[ast.FunctionDef] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ExceptHandler(self, node):
            if all(isinstance(item, SILENT) for item in node.body):
                at_handler = "#" in lines[node.lineno - 1] or any(
                    "#" in line
                    for line in lines[
                        node.lineno : max(
                            getattr(item, "end_lineno", node.lineno) for item in node.body
                        )
                    ]
                )
                documented = bool(self.stack) and bool(ast.get_docstring(self.stack[-1]))
                if not at_handler and not documented:
                    found.append(
                        (node.lineno, self.stack[-1].name if self.stack else "<module>")
                    )
            self.generic_visit(node)

    Visit().visit(tree)
    return found


def test_the_guard_catches_an_unexplained_swallow() -> None:
    """الضابط: ابتلاع بلا سبب يسقط، ومعه سبب يمرّ."""
    bare = "def f():\n    try:\n        pass\n    except OSError:\n        return 1\n"
    assert unexplained(bare) == [(4, "f")]
    documented = (
        'def f():\n    """يقرأ، وإن فشل يعيد واحداً."""\n'
        "    try:\n        pass\n    except OSError:\n        return 1\n"
    )
    assert unexplained(documented) == []
    commented = (
        "def f():\n    try:\n        pass\n    except OSError:  # ملف غائب: واحد\n"
        "        return 1\n"
    )
    assert unexplained(commented) == []


def test_the_guard_reads_the_program() -> None:
    files = program_files()
    assert len(files) >= 12, len(files)
    # موضع معروف فيه ابتلاع موثَّق، فالحارس يقرأ الشجرة فعلاً.
    assert unexplained((ROOT / "ui" / "justified.py").read_text(encoding="utf-8")) == []


def test_no_silent_swallow_without_a_reason() -> None:
    offenders: list[str] = []
    for path in program_files():
        for line, name in unexplained(path.read_text(encoding="utf-8")):
            if f"{path.name}:{line}" in EXEMPT:
                continue
            offenders.append(f"{path.name}:{line} {name}")
    assert not offenders, "ابتلاع بلا سبب مكتوب: " + "، ".join(offenders)


def test_every_exemption_has_a_reason() -> None:
    for where, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {where}"
