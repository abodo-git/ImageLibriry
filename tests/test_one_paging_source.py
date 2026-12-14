"""حراسة: للعرض مصدر صفحة واحد، والتحديد والرسم يقرآن منه.

كان الشرط - «شرائح؟ فمسار، وإلا استعلام» - مكتوباً في ثلاثة مواضع: بناء
الصفحة الأولى، وإضافة الصفحة التالية، و``_view_paths`` التي يحدّد منها زرّ
«حدّد كل ما في العرض». نسخة تختلف عن أخرى تعني زرّاً يعمل على غير ما يُرى،
وهو عيب لا يظهر إلا في مكتبة فيها تصفية أو طيّ.

الفحص لا يحتاج صفحة ولا ``_badges``: يسأل الشيفرة من يبني الصفحة. النداءان
``page_of_paths`` و``page_with_total`` لا يجوز أن يوجدا خارج ``_view_page``،
و``_view_paths`` لا بد أن تُقرأ منه - أي أن التحديد والرسم يتشاركان القاعدة.
"""

from __future__ import annotations

import ast
from pathlib import Path

LIBRARY_UI = Path(__file__).resolve().parent.parent / "ui" / "library.py"
PAGING_CALLS = ("page_of_paths", "page_with_total")


def functions(tree: ast.AST) -> dict[str, ast.AST]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def paging_callers(tree: ast.AST) -> set[str]:
    """الدوال التي تنادي واجهة الصفحات في المكتبة مباشرة."""
    callers: set[str] = set()
    for name, node in functions(tree).items():
        for child in ast.walk(node):
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr in PAGING_CALLS
            ):
                callers.add(name)
    return callers


def test_only_one_function_asks_the_library_for_a_page() -> None:
    tree = ast.parse(LIBRARY_UI.read_text(encoding="utf-8"))
    assert paging_callers(tree) == {"_view_page"}, (
        f"دوال تبني الصفحة بنفسها: {sorted(paging_callers(tree))}"
    )


def test_the_selection_and_the_grid_share_the_page_source() -> None:
    """التحديد يمرّ على ``_view_paths``، وهي تقرأ من الشرائح مرة واحدة."""
    tree = ast.parse(LIBRARY_UI.read_text(encoding="utf-8"))
    where = functions(tree)["_view_paths"]
    used = {
        node.func.attr
        for node in ast.walk(where)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "_no_thumb_paths" in used and "_guessed_date_paths" in used, used


def test_the_guard_catches_a_second_paging_caller(tmp_path: Path) -> None:
    """حارس لا يفشل أبداً ليس حارساً."""
    source = (
        "class X:\n"
        "    def _view_page(self, offset, limit):\n"
        "        return self.library.page_with_total(offset, limit, None, '', None)\n"
        "    def _append_page(self):\n"
        "        return self.library.page_of_paths([], 0, 1)\n"
    )
    assert paging_callers(ast.parse(source)) == {"_view_page", "_append_page"}
