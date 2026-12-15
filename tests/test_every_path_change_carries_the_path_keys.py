"""كل موضع يغيّر مفتاح الصفّ ينقل معه كل ما مفتاحه المسار.

قيس (00:06): سبعة مواضع تكتب `UPDATE items SET rel_path`. ستّة منها تنقل
سجلّي الفشل وعضوية التكرار، وواحد — ترحيل مفاتيح السلة `_migrate_trashed_keys`
— ينقل سجلّي الفشل وحدهما. فمكتبة قُدّمت من نسخة أقدم (مفتاح الصفّ في السلة
ما زال مسار Data) كان ترحيلها يترك عضوية التكرار على مسار لا صفّ له ولا ملف،
فصورة جديدة تصل إلى ذلك المسار ترث مجموعة تكرار لا تخصّها، وشاشة التكرارات
تعرضها قرينة صورة لم ترها — وشاشة التكرارات تعرض حذفاً.

والقاعدة هنا ليست «لا تنسَ»: الفحص يعدّ المواضع من الشيفرة ويطلب في كل موضع
النداءين معاً (سجلّي الفشل، وعضوية التكرار)، أو إعفاءً مكتوباً. ومن يضيف موضعاً
ثامناً يمرّ على هذا الفحص، والعدد مثبَّت فلا يمرّ موضع جديد صامتاً.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "core.py"
MARKER = "UPDATE items SET rel_path"
# عدد المواضع المقيس (00:06). موضع جديد يعني قراراً جديداً: يُضاف هنا بعد أن
# يُنقل معه ما مفتاحه المسار، أو يُعفى بسبب مكتوب.
SITES = 7
EXEMPT: dict[str, str] = {}


def path_change_sites(tree: ast.AST) -> dict[str, set[str]]:
    """كل دالة فيها كتابة مفتاح الصفّ، وما تنقله من مخازن مفتاحها المسار."""
    found: dict[str, set[str]] = {}

    def walk(node: ast.AST, path: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            name = getattr(child, "name", None)
            nested = path + ((name,) if isinstance(child, ast.FunctionDef) else ())
            if isinstance(child, ast.FunctionDef) and writes_the_key_directly(child):
                found[".".join(nested)] = moved_stores(child)
            walk(child, nested)

    walk(tree, ())
    return found


def writes_the_key_directly(function: ast.FunctionDef) -> bool:
    """الكتابة في جسم هذه الدالة نفسها، لا في دالة داخلية تُنادى منها.

    وإلا عُدّت الحاوية موضعاً ثانياً (`_scan` و`rename_category`)، وصار العدد
    ضِعف الحقيقة.
    """

    def scan(node: ast.AST) -> bool:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef):
                continue
            if (
                isinstance(child, ast.Constant)
                and isinstance(child.value, str)
                and MARKER in child.value
            ):
                return True
            if scan(child):
                return True
        return False

    return scan(function)


def moved_stores(function: ast.FunctionDef) -> set[str]:
    stores: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Attribute):
            stores.add(node.attr)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "duplicate_members" in node.value
        ):
            stores.add("duplicate_members")
    return stores


def test_the_guard_reads_the_whole_tree() -> None:
    sites = path_change_sites(ast.parse(SOURCE.read_text(encoding="utf-8")))
    assert len(sites) == SITES, sorted(sites)


def test_every_path_change_carries_the_failure_records_and_the_membership() -> None:
    sites = path_change_sites(ast.parse(SOURCE.read_text(encoding="utf-8")))
    missing: list[str] = []
    for name, stores in sorted(sites.items()):
        if name in EXEMPT:
            continue
        if "_carry_failure_records" not in stores:
            missing.append(f"{name}: سجلّا الفشل")
        if "duplicate_members" not in stores:
            missing.append(f"{name}: عضوية التكرار")
    assert not missing, "مواضع تغيّر المفتاح ولا تنقل ما مفتاحه المسار: " + "، ".join(missing)


def test_the_guard_catches_a_site_that_forgets_the_membership() -> None:
    """الضابط: دالة تنقل سجلّي الفشل وحدها تُسقط، ودالة تنقل الاثنين تمرّ."""
    half = ast.parse(
        "def move(old, new):\n"
        "    conn.execute('UPDATE items SET rel_path = ? WHERE rel_path = ?', (new, old))\n"
        "    self._carry_failure_records(old, new)\n"
    )
    assert "duplicate_members" not in moved_stores(half.body[0])
    whole = ast.parse(
        "def move(old, new):\n"
        "    conn.execute('UPDATE items SET rel_path = ? WHERE rel_path = ?', (new, old))\n"
        "    self._carry_failure_records(old, new)\n"
        "    conn.execute('UPDATE duplicate_members SET rel_path = ?', (new,))\n"
    )
    assert "duplicate_members" in moved_stores(whole.body[0])
