"""حراسة: مُنشئ شرط البحث واحد، ولا مسار يبني شرطه بنفسه.

العيب الذي عولج في 987bc01 كان مسارَي بحث يتشاركان الكلمة نفسها ولا
يتشاركان القاعدة: «أحمد» و«احمد» كلمتان عند كل منهما. إصلاح مسار وترك آخر
هو كيف يعود العيب بعد إصلاحه، فالحارس هنا لا يختبر النتيجة بل الموضع: من
يبني شرط البحث؟

الشكلان المحروسان:
1. نصّان يدلّان على شرط بحث - ``instr(lower(`` و``items_fts MATCH`` - لا
   يجوز أن يوجد أيٌّ منهما خارج ``_where``، فهو المُنشئ الوحيد.
2. و``_where`` نفسه لا بد أن يمرّ على ``spelling_variants``، وإلا صار
   المُنشئ الوحيد مُنشئاً بلا القاعدة.
"""

from __future__ import annotations

import ast
from pathlib import Path

import core

CORE = Path(core.__file__)
SEARCH_MARKERS = ("instr(lower(", "items_fts MATCH")


def functions(tree: ast.AST) -> dict[str, ast.AST]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def search_predicate_owners(tree: ast.AST) -> set[str]:
    """الدوال التي تحمل نصّاً يبني شرط بحث."""
    owners: set[str] = set()
    for name, node in functions(tree).items():
        for child in ast.walk(node):
            is_text = isinstance(child, ast.Constant) and isinstance(
                child.value, str
            )
            if is_text and any(
                marker in str(child.value) for marker in SEARCH_MARKERS
            ):
                owners.add(name)
    return owners


def test_only_one_function_builds_a_search_predicate() -> None:
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    assert search_predicate_owners(tree) == {"_where"}, (
        f"دوال تبني شرط بحث: {sorted(search_predicate_owners(tree))}"
    )


def test_the_search_builder_uses_the_spelling_helper() -> None:
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    where = functions(tree)["_where"]
    used = {
        node.func.id
        for node in ast.walk(where)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "spelling_variants" in used, "_where لا يمرّ على spelling_variants"


def test_the_guard_catches_a_second_builder(tmp_path: Path) -> None:
    """حارس لا يفشل أبداً ليس حارساً."""
    source = (
        "def _where(self):\n"
        "    return \"instr(lower(name), ?) > 0\", []\n"
        "def search_elsewhere(self):\n"
        "    return \"instr(lower(name), ?) > 0\", []\n"
    )
    assert search_predicate_owners(ast.parse(source)) == {
        "_where",
        "search_elsewhere",
    }
