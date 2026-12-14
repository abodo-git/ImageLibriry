"""حارس: كل زر داخل حوار في هذا البرنامج له معالج.

الزر الذي لا يفعل شيئاً أسوأ من غياب الزر: صاحبه يضغطه، ولا يحدث شيء، فيظن أن
البرنامج علِق. وقد وقع ذلك فعلاً — لا بلا معالج، بل بمعالج لا يُنفَّذ (نداء
غير متزامن بلا انتظار في زر «إغلاق»، أُصلح). هذا الحارس يمسك النصف الآخر:
زر بلا معالج أصلاً.

يُقرأ بـast لا بنصّ: الزر يُطلب داخل عقدة `ft.AlertDialog`، ويُشترط له
on_click أو on_change أو on_select. والجرد يُطبع كاملاً ليكون مرجعاً.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [*sorted((ROOT / "ui").glob("*.py")), ROOT / "main.py"]

# الأزرار التي تُضغط في الحوارات. القائمة صريحة لتمييزها عن عناصر أخرى لها
# on_change أيضاً (خانة نص، مفتاح تبديل).
BUTTONS = {
    "FilledButton",
    "TextButton",
    "OutlinedButton",
    "FilledTonalButton",
    "IconButton",
    "CupertinoButton",
    "CupertinoFilledButton",
}
HANDLERS = {"on_click", "on_change", "on_select"}


def button_calls(path: Path) -> list[tuple[int, str, str, set[str]]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[int, str, str, set[str]]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
        if name != "AlertDialog":
            continue
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            inner_name = getattr(inner.func, "attr", None)
            if inner_name not in BUTTONS:
                continue
            label = ""
            for arg in inner.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    label = arg.value
            keywords = {k.arg for k in inner.keywords if k.arg}
            for keyword in inner.keywords:
                if keyword.arg == "content" and isinstance(keyword.value, ast.Constant):
                    label = label or str(keyword.value.value)
            found.append((inner.lineno, path.name, label or inner_name, keywords))
    return found


def test_every_button_in_a_dialog_has_a_handler() -> None:
    offenders: list[str] = []
    total = 0
    for path in SOURCES:
        for lineno, filename, label, keywords in button_calls(path):
            total += 1
            if not (keywords & HANDLERS):
                offenders.append(f"{filename}:{lineno} «{label}»")
    assert total >= 40, f"الجرد نقص: {total} زراً فقط — تغيّر المسح أو المصادر"
    assert offenders == [], "أزرار في حوارات بلا معالج: " + ", ".join(offenders)


def test_the_scan_finds_buttons_at_all() -> None:
    """ضابط: لو تغيّر شكل البناء وصار المسح أعمى، يسقط هذا قبل الحارس."""
    labels = [label for path in SOURCES for _, _, label, _ in button_calls(path)]
    assert "إغلاق" in labels, labels[:20]
    assert "حفظ" in labels, labels[:20]
