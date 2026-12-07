"""قاعدة: ما يلمس الشاشة من عمل خلفي يمر بـ on_ui_thread، وإلا لا يصل.

قيست المشكلة على الشاشة: حوار من خيط خلفي لا يظهر، ونفسه عبر حلقة الأحداث
يظهر، وتغيير لون الصفحة من الخيط لا يصل. فكل نداء يرسم من داخل عمل خلفي
(حوار، رسالة، إغلاق حوار، إعادة بناء القائمة) لازم أن يكون داخل
``self.on_ui_thread(...)``.

هذا الملف يفحص الشيفرة نفسها بـ ast: يجد الدوال التي تُسلَّم إلى خيط، ثم يرفض
أي نداء رسم داخلها خارج ``on_ui_thread``. ومعه اختبار يزرع الخطأ في نص ويؤكد
أن الفحص يمسكه، فلا يكون حارساً يمر دائماً.
"""

from __future__ import annotations

import ast
from pathlib import Path

import main as app_module
from ui import base as base_module

# ما يرسم على الشاشة، ولا يصل إن نُودي من خيط العمل.
UI_CALLS = {
    "show_dialog",
    "pop_dialog",
    "show_library",
    "show_detail",
    "show_crop",
    "_toast",
    "_error",
    "_toast_undo",
    "_refresh_list",
    "_trash_dialog",
    "open_library_dialog",
}

THREAD_FACTORIES = {"Thread", "DedupeScanner", "ThumbWorker"}
THREAD_RUNNERS = {"run_thread", "runner"}
THREAD_KEYWORDS = {"target", "on_progress", "on_done", "progress", "counting"}


def app_sources() -> list[Path]:
    ui_dir = Path(base_module.__file__).parent
    return [Path(app_module.__file__), *sorted(ui_dir.glob("*.py"))]


def _name_of(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    return ""


def _functions(tree: ast.AST) -> dict[str, list[ast.AST]]:
    found: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            found.setdefault(getattr(node, "name", "<lambda>"), []).append(node)
    return found


def _thread_callbacks(tree: ast.AST) -> set[str]:
    """أسماء الدوال التي تُسلَّم إلى خيط أو تُنادى من خيط."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = _name_of(node.func)
        if func in THREAD_RUNNERS and node.args:
            names.add(_name_of(node.args[0]))
        if func in THREAD_FACTORIES:
            for keyword in node.keywords:
                if keyword.arg in THREAD_KEYWORDS:
                    names.add(_name_of(keyword.value))
        for keyword in node.keywords:
            if keyword.arg in {"progress", "counting"}:
                names.add(_name_of(keyword.value))
    names.discard("")
    return names


def _inside_on_ui_thread(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    child = node
    parent = parents.get(id(child))
    while parent is not None:
        if isinstance(parent, ast.Call) and _name_of(parent.func) == "on_ui_thread":
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return False
        child, parent = parent, parents.get(id(parent))
    return False


def ui_calls_from_threads(source: str, filename: str = "<text>") -> list[str]:
    """نداءات الرسم داخل دوال الخيوط، خارج on_ui_thread."""
    tree = ast.parse(source, filename=filename)
    parents: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[id(child)] = parent
    functions = _functions(tree)
    offenders: list[str] = []
    for name in _thread_callbacks(tree):
        for function in functions.get(name, []):
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                called = _name_of(node.func)
                if called in UI_CALLS and not _inside_on_ui_thread(node, parents):
                    offenders.append(f"{filename}:{node.lineno} {name} → {called}")
    return offenders


def test_no_background_path_draws_without_the_ui_thread() -> None:
    offenders: list[str] = []
    for path in app_sources():
        offenders.extend(
            ui_calls_from_threads(path.read_text(encoding="utf-8"), path.name)
        )
    assert offenders == [], (
        "نداء رسم من خيط بلا on_ui_thread: " + "، ".join(offenders)
    )


def test_the_sweep_catches_an_injected_defect() -> None:
    """حارس يمر دائماً لا يحرس: نزرع الخطأ ونتأكد أن الفحص يمسكه."""
    broken = '''
class Screen:
    def refresh(self):
        def work():
            self.library.scan()
            self._toast("تم")

        runner = getattr(self.page, "run_thread", None)
        runner(work)
'''
    assert ui_calls_from_threads(broken, "broken.py") == ["broken.py:6 work → _toast"]

    fixed = '''
class Screen:
    def refresh(self):
        def work():
            self.library.scan()
            self.on_ui_thread(lambda: self._toast("تم"))

        runner = getattr(self.page, "run_thread", None)
        runner(work)
'''
    assert ui_calls_from_threads(fixed, "fixed.py") == []


def test_the_helper_runs_inline_without_a_loop() -> None:
    from test_ui_flows import FakePage

    from ui.base import ScreenBase

    class Screen(ScreenBase):
        pass

    screen = Screen()
    screen.page = FakePage()
    seen: list[int] = []
    screen.on_ui_thread(lambda: seen.append(1))
    assert seen == [1]
