"""عدد المواضع التي تعيد تسمية ملف من وراء المستخدم معروف، ومحكوم عليه واحداً واحداً.

راجعنا العائلة كلها بآليتها لا بصيد الأمثلة: كل حلقة ``while <path>.exists()``
في ``core.py``. هذا الاختبار يجعل المراجعة قاعدة على الملف لا حقيقة عن اليوم:
موضع سابع يظهر بعد شهر في مسار جديد يُسقطه، فيُحكم عليه ويُكتب في الجدول.

والجدول يقول حكم كل موضع: أُصلح (وبأي التزام)، أو نظيف (ولماذا).
"""

from __future__ import annotations

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "core.py"

# الموضع -> الحكم. ومن أضاف موضعاً جديداً أضاف سطره هنا بعد أن يحكم عليه.
RENAME_SITES: dict[str, str] = {
    # الاسم على القرص يتغيّر والرسالة تقول المعروض: أُصلح
    "restore_from_trash": "fixed cde16cd: the toast names the new file name",
    "move_to_category": "fixed c303ebd: the toast names the new file name",
    # تعيد التسمية داخل مجلد السلة، والصفّ يحفظ المسار الجديد: لا شيء يُقال للمستخدم
    "trash": "clean: the row keeps rel_path and stores trash_path; restore returns the old name",
    # الاسم مولَّد من التاريخ، لا اسم المستخدم: لاحقة على اسم مولَّد ليست مفاجأة
    "import_one": "clean: the name is generated from the date, not chosen by the user",
    "add_image": "clean: the name is generated from the date, not chosen by the user",
    # التصدير المفرد يطبع target.name؛ الدفعة لا تسمّي، وهو البند القادم
    "_export_target": "clean for the single export (prints target.name); the batch line is next",
}


def rename_loops() -> dict[str, int]:
    """اسم الدالة التي فيها الحلقة -> سطرها، لأول حلقة فيها."""
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    found: dict[str, int] = {}

    def walk(node: ast.AST, function: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            name = function
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = child.name
            if (
                isinstance(child, ast.While)
                and "'exists'" in ast.dump(child.test)
                and name is not None
                and name not in found
            ):
                found[name] = child.lineno
            walk(child, name)

    walk(tree, None)
    return found


def test_every_rename_loop_is_on_the_list_with_a_verdict() -> None:
    found = rename_loops()
    missing = sorted(set(found) - set(RENAME_SITES))
    gone = sorted(set(RENAME_SITES) - set(found))
    assert missing == [], (
        "حلقة إعادة تسمية جديدة بلا حكم مكتوب: "
        f"{[(name, found[name]) for name in missing]}"
        " - احكم عليها ثم أضف سطرها في RENAME_SITES"
    )
    assert gone == [], (
        f"حلقة اختفت من الكود وما زال لها سطر في الجدول: {gone}"
        " - احذف سطرها، وإلا صار الجدول يصف كوداً لم يبقَ"
    )


def test_each_verdict_says_what_was_decided() -> None:
    for name, verdict in RENAME_SITES.items():
        assert verdict.startswith(("fixed ", "clean")), (
            f"حكم بلا معنى في «{name}»: {verdict!r}"
        )
        assert len(verdict.split()) >= 4, f"حكم لا يقول شيئاً في «{name}»: {verdict!r}"
