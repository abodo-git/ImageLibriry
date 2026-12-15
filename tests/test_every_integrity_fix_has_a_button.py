"""قاعدة: كل إصلاح يقترحه فحص المكتبة له زرّ يعمل، أو يُقال إنه بلا زرّ.

قيس (20:48): `_render_integrity_rows` يطلب المعالج بـ``getattr(self, row.action)``
ولا يضيف الزرّ إن عاد ``None`` — فاسم فعل مكتوب خطأً، أو دالة أُعيدت تسميتها،
تُسقط الزرّ بصمت ويبقى السطر يقول «تعذّر كذا» بلا مخرج. والأسماء الأربعة
اليوم موجودة كلها، وهذه حارسة تمرّ اليوم تمنع أن يسقط واحد بصمت.
وإن سقط، فالسطر يقول ما يُفعل نصًّا بدل أن يُسكت.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def row_actions() -> list[str]:
    tree = ast.parse((ROOT / "ui" / "base.py").read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", ""))
        if name != "IntegrityRow":
            continue
        for keyword in node.keywords:
            if keyword.arg == "action" and isinstance(keyword.value, ast.Constant):
                found.append(keyword.value.value)
    return found


def settings_methods() -> set[str]:
    tree = ast.parse((ROOT / "ui" / "settings.py").read_text(encoding="utf-8"))
    return {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}


def test_the_rows_name_actions() -> None:
    """النطاق نفسه مقيس: صفر أسماء يعني حارسًا لا يقيس شيئًا."""
    assert len(row_actions()) >= 4, row_actions()


def test_every_action_is_a_method_on_the_settings_screen() -> None:
    methods = settings_methods()
    missing = [action for action in row_actions() if action not in methods]
    assert not missing, "أفعال في تقرير المكتبة ليست دوالًّا في شاشة الإعدادات: " + "، ".join(
        missing
    )


def test_a_fix_without_a_handler_is_still_named() -> None:
    """الضابط على النصّ: الفرع الذي يقول «الإصلاح: …» موجود في الشاشة."""
    source = (ROOT / "ui" / "settings.py").read_text(encoding="utf-8")
    assert "الإصلاح: {row.fix}" in source, "سطر الإصلاح بلا زرّ غير مكتوب"
