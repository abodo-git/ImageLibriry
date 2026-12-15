"""قاعدة: معالج زرّ يقرأ الفهرس أو يكتب فيه لا يخرج منه استثناء بلا كلمة.

قيس (14:53): سبعة معالجات تنادي `self.library.…` بلا `try` — `unlink` في شاشة
التفاصيل (فكّ الربط)، و`save` في نموذج الإضافة (تسجيل فشل المصغرة داخل
`except`)، و`_retry_missing_thumbs` (المسح والقياس قبل حلقتها المحروسة)،
و`_select_all_in_view`، و`_batch_move_to_category`، و`_import_root_photos`
(حيث `except OSError` وحده)، و`confirm_empty` في السلة. فشل قراءة أو قفل فهرس
في أي منها يخرج من المعالج: الزرّ لا يفعل شيئاً ولا يقول لماذا — وهو نفس عيب
الأبواب، لكن في الزرّ لا في الشاشة.

والحارس يقيس ما يُقاس: يقرأ `ui/` بـ`ast`، ويجمع كل دالة تُستعمل معالجاً
(`on_click`، `on_change`، `on_submit`، `on_dismiss`)، ويطلب أن يكون كل نداء
`self.library.…` في جسمها داخل `try` يلتقط الثلاثة أو `Exception`. والدوال
الداخلية تُقاس على حدة (خيط العمل أو `run_batch` هما من يلتقط هناك)، ولهذا لا
يُنزل الحارس إلى داخل `def` متداخلة.
"""

from __future__ import annotations

import ast
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui"

HANDLER_KEYWORDS = {"on_click", "on_change", "on_submit", "on_dismiss"}
TRIO = {"OSError", "ValueError", "sqlite3.Error"}


def speaks(handlers: list[ast.ExceptHandler]) -> bool:
    caught: set[str] = set()
    for handler in handlers:
        kind = handler.type
        items = kind.elts if isinstance(kind, ast.Tuple) else [kind]
        for item in items:
            if isinstance(item, ast.Name):
                caught.add(item.id)
            elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
                caught.add(f"{item.value.id}.{item.attr}")
    return caught >= TRIO or "Exception" in caught


def handler_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg not in HANDLER_KEYWORDS:
                continue
            value = keyword.value
            if isinstance(value, ast.Name):
                names.add(value.id)
            elif isinstance(value, ast.Attribute):
                names.add(value.attr)
    return names


def bare_library_calls(fn: ast.FunctionDef) -> list[str]:
    """نداءات ``self.library.…`` في هذا الجسم خارج كل ``try`` يقول فشله.

    الدوال المتداخلة تُتخطّى: الخيط يلتقط بنفسه (``except Exception`` في
    عامل الخيط) و``run_batch`` يلتقط لكل عنصر، فحارسها هناك لا هنا.
    """
    found: list[str] = []

    def walk(node: ast.AST, protected: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Try):
                inner = protected or speaks(child.handlers)
                for statement in child.body:
                    walk(statement, inner)
                for handler in child.handlers:
                    walk(handler, protected)
                for statement in list(child.orelse) + list(child.finalbody):
                    walk(statement, protected)
                continue
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
                chain = ast.unparse(child.func)
                if chain.startswith("self.library.") and not protected:
                    found.append(chain)
            walk(child, protected)

    walk(fn, False)
    return sorted(set(found))


def offenders_in(tree: ast.AST) -> list[str]:
    names = handler_names(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in names:
            continue
        for chain in bare_library_calls(node):
            found.append(f"{node.name}:{node.lineno} {chain}")
    return found


def test_the_guard_reads_the_handlers() -> None:
    """النطاق نفسه مقيس: حارس لا يجد معالجات لا يحرس شيئاً."""
    total = 0
    for path in sorted(UI.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        total += len(handler_names(tree))
    assert total >= 40, total


def test_every_handler_that_touches_the_index_says_its_failure() -> None:
    offenders: list[str] = []
    for path in sorted(UI.glob("*.py")):
        for item in offenders_in(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{path.name}:{item}")
    assert not offenders, "معالجات تنادي الفهرس بلا حارس: " + "، ".join(offenders)


def test_the_rule_catches_a_bare_handler() -> None:
    """الضابط: معالج بلا ``try`` يسقط، ونفسه داخل ``try`` يمرّ."""
    bare = ast.parse(
        "def unlink(_event):\n"
        "    self.library.unlink_duplicate(entry.rel_path)\n"
        "    self.show_detail(entry)\n"
        "ft.FilledButton('x', on_click=unlink)\n"
    )
    assert offenders_in(bare) == ["unlink:1 self.library.unlink_duplicate"]
    guarded = ast.parse(
        "def unlink(_event):\n"
        "    try:\n"
        "        self.library.unlink_duplicate(entry.rel_path)\n"
        "    except (OSError, ValueError, sqlite3.Error) as exc:\n"
        "        self._error(exc)\n"
        "        return\n"
        "    self.show_detail(entry)\n"
        "ft.FilledButton('x', on_click=unlink)\n"
    )
    assert offenders_in(guarded) == []
    # والمعالج الذي يعمل في خيط: الحارس لا ينزل إلى الدالة المتداخلة.
    threaded = ast.parse(
        "def confirm(_event):\n"
        "    def work():\n"
        "        self.library.empty_trash()\n"
        "    self.page.run_thread(work)\n"
        "ft.FilledButton('x', on_click=confirm)\n"
    )
    assert offenders_in(threaded) == []


def test_no_library_call_sits_bare_inside_an_except_handler() -> None:
    """معالج الفشل لا يفشل بصمت: النداء داخله محروس أيضاً.

    قيس (14:53): ``record_thumb_failure`` في نموذج الإضافة كان النداء الوحيد
    في ``ui/`` داخل ``except`` بلا حارس، فقفل الفهرس هناك كان يُسكت الكلمة عن
    المصغرة وعن سببها معاً.
    """
    offenders: list[str] = []
    for path in sorted(UI.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for handler in [node for node in ast.walk(fn) if isinstance(node, ast.ExceptHandler)]:
                for call in ast.walk(handler):
                    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                        continue
                    chain = ast.unparse(call.func)
                    if not chain.startswith("self.library."):
                        continue
                    guarded = any(
                        isinstance(inner, ast.Try)
                        and speaks(inner.handlers)
                        and call in ast.walk(inner)
                        for inner in ast.walk(handler)
                    )
                    if not guarded:
                        offenders.append(f"{path.name}:{fn.name}:{handler.lineno} {chain}")
    assert not offenders, "نداء الفهرس داخل معالج فشل بلا حارس: " + "، ".join(offenders)
