"""قاعدة: لا معالج يلتقط اثنين من الثلاثة — الفهرس يُنسى مرة ثالثة.

قيس (09:22 و09:23): ``_apply_restore`` كان يمسك ``OSError`` و``ValueError``
ويسقط ``sqlite3.Error``، ففهرس مقفل يخرج من معالج «تراجع» بلا كلمة. وهذا نفس
العيب الموثَّق في ``run_batch`` وفي زرّ الحفظ: **ثلاث مرات**. فالقاعدة تُعدّ.

والحارس يقرأ `ui/` و`core.py` و`main.py` بـ``ast``، ويسقط على كل ``except``
يلتقط ``OSError`` و``ValueError`` ولا يلتقط ``sqlite3.Error`` ولا ``Exception``
— إلا ما أُعفي بسبب مكتوب: قراءة ملف لا فهرس فيها.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# إعفاءات بأسبابها: دالة تقرأ ملفاً أو تنظّم رسوماً، ولا تلمس الفهرس.
EXEMPT: dict[str, str] = {
    "aspect_from_file": (
        "تقرأ ترويسة ملف صورة لحساب نسبة العرض؛ لا فهرس ولا صفّ. وما لا يُقرأ "
        "يُعامل كمربع."
    ),
    "_read_settings": (
        "تقرأ ملف إعدادات JSON؛ ``ValueError`` هنا هو خطأ التحليل، ولا فهرس "
        "في هذا المسار."
    ),
    "_migrate_legacy": (
        "معالج تحليل ملف JSON قديم، لا معالج فهرس. وما يكتبه في القاعدة داخل "
        "المعالج (``_set_meta`` والالتزام) يقع عند فتح المكتبة، ومساري الفتح "
        "محروسان بالثلاثة: الإقلاع في ``main`` (قرار 35) وإعادة الفتح في "
        "``_reload_library``."
    ),
}


def caught_names(handler: ast.ExceptHandler) -> set[str]:
    kind = handler.type
    items = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    names: set[str] = set()
    for item in items:
        if isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
            names.add(f"{item.value.id}.{item.attr}")
    return names


def two_of_three(tree: ast.AST) -> list[tuple[int, str]]:
    """(السطر، اسم الدالة) لكل معالج يلتقط اثنين ويسقط الثالث."""
    found: list[tuple[int, str]] = []

    class Visit(ast.NodeVisitor):
        def __init__(self) -> None:
            self.stack: list[str] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ExceptHandler(self, node):
            names = caught_names(node)
            if (
                "OSError" in names
                and "ValueError" in names
                and "sqlite3.Error" not in names
                and "Exception" not in names
            ):
                found.append((node.lineno, self.stack[-1] if self.stack else "<module>"))
            self.generic_visit(node)

    Visit().visit(tree)
    return found


def sources() -> list[Path]:
    return [*(ROOT / "ui").glob("*.py"), ROOT / "core.py", ROOT / "main.py"]


def test_the_guard_catches_two_of_three() -> None:
    """الضابط: الاثنان يسقطان، والثلاثة تمرّ."""
    planted = ast.parse(
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except (OSError, ValueError):\n"
        "        pass\n"
    )
    assert two_of_three(planted) == [(4, "f")]
    full = ast.parse(
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except (OSError, ValueError, sqlite3.Error):\n"
        "        pass\n"
    )
    assert two_of_three(full) == []


def test_the_guard_reads_the_whole_tree() -> None:
    files = sources()
    assert len(files) >= 12, len(files)
    names = {
        name
        for path in files
        for _line, name in two_of_three(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert "_read_settings" in names, "الحارس لم يقرأ core.py"


def test_no_handler_catches_two_of_the_three() -> None:
    offenders: list[str] = []
    for path in sources():
        for line, name in two_of_three(ast.parse(path.read_text(encoding="utf-8"))):
            if name in EXEMPT:
                continue
            offenders.append(f"{path.name}:{line} {name}")
    assert not offenders, "معالج يلتقط اثنين ويسقط الفهرس: " + "، ".join(offenders)


def test_every_exemption_has_a_reason() -> None:
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"


def calls_the_library(node: ast.AST) -> bool:
    """هل يلمس هذا الـ``try`` المكتبة (فهرسه) في جسمه؟"""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            base = sub.func.value
            if isinstance(base, ast.Attribute) and base.attr == "library":
                return True
            if isinstance(base, ast.Name) and base.id == "library":
                return True
    return False


def uncovered_library_tries(tree: ast.AST) -> list[tuple[int, str]]:
    """``try`` يلمس المكتبة ولا معالج فيه يغطّي ``sqlite3.Error``."""
    found: list[tuple[int, str]] = []

    class Visit(ast.NodeVisitor):
        def __init__(self) -> None:
            self.stack: list[str] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Try(self, node):
            if calls_the_library(node) and node.handlers:
                covered = any(
                    {"Exception", "BaseException", "sqlite3.Error"} & caught_names(handler)
                    for handler in node.handlers
                )
                if not covered:
                    found.append((node.lineno, self.stack[-1] if self.stack else "<module>"))
            self.generic_visit(node)

    Visit().visit(tree)
    return found


def test_a_try_that_touches_the_library_covers_the_index() -> None:
    """القاعدة الأوسع: أي ``try`` يلمس المكتبة لا يترك الفهرس خارج الحارس.

    قيس (09:47): ``link_duplicates`` في حوار التكرارات كان داخل ``try`` يمسك
    ``ValueError`` وحده، ففهرس مقفل يخرج من المعالج والحوار يبقى مفتوحاً بلا
    كلمة. وهذا شكل ثالث لنفس العيب: ليس «اثنين من الثلاثة» بل «واحد فقط».
    """
    offenders: list[str] = []
    for path in sources():
        for line, name in uncovered_library_tries(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{path.name}:{line} {name}")
    assert not offenders, "try يلمس المكتبة بلا تغطية للفهرس: " + "، ".join(offenders)


# ---------------------------------------------------------------------------
# الشكل الرابع: معالج زرّ ينادي المكتبة بلا حارس أصلاً
# ---------------------------------------------------------------------------

HANDLER_PREFIXES = ("_on_", "_apply_", "_clear_")
HANDLER_NAMES = ("save", "confirm")

# إعفاءات بأسبابها، مفتاحها «الملف:الدالة».
HANDLER_EXEMPT: dict[str, str] = {
    "dedupe.py:confirm": (
        "النقل كله داخل ``run_batch``، وهو يلتقط فشل كل مجموعة ويسمّيها "
        "(ويحرسه حارس تصنيف الدفعات). فلا نداء مكتبة خارج الحارس هنا."
    ),
}


def handler_functions(tree: ast.AST) -> list[ast.FunctionDef]:
    found: list[ast.FunctionDef] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and (
            node.name.startswith(HANDLER_PREFIXES) or node.name in HANDLER_NAMES
        ):
            found.append(node)
    return found


def test_every_action_handler_that_touches_the_library_covers_the_index() -> None:
    """قيس (12:45): ثلاثة معالجات أزرار في شاشة الإعدادات تنادي المكتبة بلا
    حارس: مسح البصمات، وحفظ حدّ اللون، وحذف المعاينات. كلها تُغيّر شيئاً،
    وفشلها كان يخرج من المعالج بلا كلمة."""
    offenders: list[str] = []
    for path in sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in handler_functions(tree):
            if not calls_the_library(fn):
                continue
            covered = any(
                {"Exception", "BaseException", "sqlite3.Error"} & caught_names(handler)
                for handler in ast.walk(fn)
                if isinstance(handler, ast.ExceptHandler)
            )
            if covered or f"{path.name}:{fn.name}" in HANDLER_EXEMPT:
                continue
            offenders.append(f"{path.name}:{fn.lineno} {fn.name}")
    assert not offenders, "معالج زرّ يمسك المكتبة بلا حارس: " + "، ".join(offenders)
