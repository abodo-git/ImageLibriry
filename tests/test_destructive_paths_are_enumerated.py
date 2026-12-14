"""كل طريق إلى الفعل غير زرّ: قائمة مكتوبة، وحكم على كل سطر.

الأزرار صارت تُسأل عنها (docs/ui-actions.md)، لكن السؤال يُهدم إن وُجد طريق
ثانٍ إلى الفعل نفسه: قائمة، أو اختصار لوحة مفاتيح، أو سحب وإفلات، أو نقر
مزدوج. هذا الاختبار يمسح مسارات الوصول بآلياتها لا بالأزرار، ويجعل المراجعة
قاعدة على الملف: مسار ثامن يظهر بعد شهر يُسقطه، فيُحكم عليه ويُكتب هنا.

والمسح بالآليات: كل نداء يحمل `on_drop` أو `on_double_tap` أو `on_long_press`
أو `on_secondary_tap` أو `on_key_down` أو `on_keyboard_event`، وكل
`PopupMenuItem` و`PopupMenuButton` و`MenuBar` و`ContextMenu` و`GestureDetector`.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]

HANDLER_KEYS = {
    "on_drop",
    "on_double_tap",
    "on_long_press",
    "on_secondary_tap",
    "on_key_down",
    "on_keyboard_event",
    "on_tap",
}
CONTROLS = {
    "PopupMenuItem",
    "PopupMenuButton",
    "MenuBar",
    "ContextMenu",
    "MenuItemButton",
    "SubmenuButton",
    "GestureDetector",
}

# المسار -> الحكم. ومن أضاف مساراً جديداً أضاف سطره بعد أن يحكم عليه.
ACCESS_PATHS: dict[str, str] = {
    "ui/crop.py:GestureDetector:None": "scroll only: zoom, no destructive call",
    "ui/detail.py:GestureDetector:None": "scroll only: zoom, no destructive call",
    "ui/library.py:PopupMenuButton:None": "container: its items are the two below",
    "ui/library.py:PopupMenuItem:lambda:_rename_category_dialog": (
        "opens a dialog; the write behind it is rename_category (reversible)"
    ),
    "ui/library.py:PopupMenuItem:lambda:_delete_category_dialog": (
        "opens a confirm dialog; the photos go to the trash (restorable)"
    ),
    "ui/library.py:KeyboardListener:_on_key_down": (
        "Enter/Space activate _focus_action only, which is _select_category or"
        " _on_card_click (navigation and open)"
    ),
}

DESTRUCTIVE = {"purge", "empty_trash", "_apply_purge", "_confirm_purge", "_apply_delete"}


def handler_name(node: ast.AST) -> str:
    if isinstance(node, ast.Lambda):
        names = sorted(
            {
                getattr(call.func, "attr", None) or getattr(call.func, "id", None)
                for call in ast.walk(node.body)
                if isinstance(call, ast.Call)
            }
            - {None}
        )
        return "lambda:" + ",".join(names) if names else "lambda"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return "?"


def access_paths() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in FILES:
        # المفتاح نصّ ثابت في الجرد: تُوحَّد الفواصل صريحاً، لا بـas_posix
        # (حارس المستودع يمنع كتابة مسار البرنامج بـPOSIX في الاختبارات).
        relative = str(path.relative_to(ROOT)).replace(os.sep, "/")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            control = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if control in CONTROLS:
                target = None
                for keyword in node.keywords:
                    if keyword.arg in ("on_click", "on_select", "on_tap"):
                        target = handler_name(keyword.value)
                key = f"{relative}:{control}:{target}"
                found.setdefault(key, node.lineno)
            for keyword in node.keywords:
                if keyword.arg in HANDLER_KEYS:
                    key = f"{relative}:{control}:{handler_name(keyword.value)}"
                    found.setdefault(key, node.lineno)
    return found


def test_every_secondary_access_path_is_on_the_list_with_a_verdict() -> None:
    found = access_paths()
    missing = sorted(set(found) - set(ACCESS_PATHS))
    gone = sorted(set(ACCESS_PATHS) - set(found))
    assert missing == [], (
        "مسار وصول جديد بلا حكم مكتوب: " + ", ".join(f"{key} (سطر {found[key]})" for key in missing)
    )
    assert gone == [], "مسار في القائمة ولم يعد موجوداً: " + ", ".join(gone)


def _function_bodies() -> dict[str, set[str]]:
    """اسم الدالة -> أسماء النداءات داخلها، في كل ملفات الواجهة."""
    bodies: dict[str, set[str]] = {}
    for path in FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = {
                getattr(call.func, "attr", None) or getattr(call.func, "id", None)
                for call in ast.walk(node)
                if isinstance(call, ast.Call)
            }
            bodies.setdefault(node.name, set()).update(name for name in calls if name)
    return bodies


def test_no_secondary_path_reaches_a_permanent_delete() -> None:
    """الطريق الثاني لا ينادي حذفاً نهائياً مباشرة: الحذف وراء حوار يسأل."""
    bodies = _function_bodies()
    offenders: list[str] = []
    # المسحُ نفسه لا القائمة وحدها: طريق غير مسجَّل بعد ينادي حذفاً نهائياً
    # يُسقط هذا الاختبار فوراً، لا بعد أن يُسجَّل.
    for key in sorted(set(access_paths()) | set(ACCESS_PATHS)):
        handler = key.split(":", 2)[2]  # المسار:النوع:المعالج، والمعالج فيه نقطتان
        if handler.startswith("lambda:"):
            called = set(handler.split(":", 1)[1].split(","))
            if called & DESTRUCTIVE:
                offenders.append(f"{key} -> {sorted(called & DESTRUCTIVE)}")
            continue
        if handler == "None":
            continue
        reached = bodies.get(handler, set())
        if reached & DESTRUCTIVE:
            offenders.append(f"{key} -> {sorted(reached & DESTRUCTIVE)}")
    assert offenders == [], "طريق ثانٍ ينادي حذفاً نهائياً: " + ", ".join(offenders)
