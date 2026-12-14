"""حراسة صنف الافتراضي: لا مصدر تاريخ يُفترض، ولا إدخال بلا مصدر.

السبب (32cc6e5): ``_insert_entry`` كان ``date_source: str | None = "name"``،
فكل استدعاء لا يمرّر مصدراً كان يقول إن التاريخ قُرئ من الاسم - ومرّ يوم كامل
وصورة مُضافة باسم بلا تاريخ تكذب بثلاث دعاوى. الافتراضي هو الطريق الذي يسلكه
من يأتي بعدك بلا قرار.

والفحص يمسك ثلاثة أشكال:
1. أي دالة في core.py تُعلن وسيطاً اسمه ``date_source`` بقيمة افتراضية.
2. أي استدعاء لـ``_insert_entry`` لا يمرّر ``date_source`` صريحاً.
3. كل موقع إدخال مع حكمه في ``INSERT_SITES``: موقع جديد بلا حكم يُسقط الفحص،
   وموقع اختفى وبقي سطره يُسقطه أيضاً.

ودرس وقعتُ فيه: ``ast.walk`` ينسب النداء إلى الدالة الداخلية وإلى كل دالة
تحيطها (``scan_one`` و``_scan`` معاً). فالنداء يُنسب إلى أقرب دالة تحيطه عبر
خريطة الآباء، وإلا صار في الجدول موقعان لنداء واحد.
"""

from __future__ import annotations

import ast
from pathlib import Path

import core

CORE = Path(core.__file__)


def enclosing_functions(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    """خريطة الأب لكل عقدة: بها يُعرف أقرب دالة تحيط بالنداء."""
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def insert_sites(tree: ast.AST) -> list[tuple[str, int]]:
    """(اسم أقرب دالة تحيط، سطر النداء) لكل نداء لـ``_insert_entry``."""
    parents = enclosing_functions(tree)
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_insert_entry"
        ):
            continue
        owner: ast.AST | None = parents.get(node)
        while owner is not None and not isinstance(
            owner, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            owner = parents.get(owner)
        found.append((getattr(owner, "name", "<module>"), node.lineno))
    return found


def calls_without_source(tree: ast.AST) -> list[int]:
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_insert_entry"
        and not any(keyword.arg == "date_source" for keyword in node.keywords)
    ]


# كل موقع إدخال اليوم، وحكمه على مصدر التاريخ.
INSERT_SITES = {
    "scan_one": "يقرأ من الاسم أو بيانات الصورة أو وقت الملف، ويُمرّر ما قرأ",
    "import_one": "يقرأ من الاسم أو وقت الملف، ويُمرّر ما قرأ (32cc6e5)",
    "add_image": "المصدر إلزامي من المنادي: النموذج يمرّر ما عرفه، وuser إن عدّل المستخدم",
}


def test_no_function_defaults_a_date_source() -> None:
    """وسيط ``date_source`` بقيمة افتراضية هو الفخّ نفسه في دالة أخرى."""
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        arguments = node.args
        positional = arguments.posonlyargs + arguments.args
        padded = [None] * (len(positional) - len(arguments.defaults))
        for argument, default in zip(
            positional, [*padded, *arguments.defaults], strict=False
        ):
            if argument.arg == "date_source" and default is not None:
                offenders.append(f"{node.name}:{argument.lineno}")
        for argument, default in zip(
            arguments.kwonlyargs, arguments.kw_defaults, strict=False
        ):
            if argument.arg == "date_source" and default is not None:
                offenders.append(f"{node.name}:{argument.lineno}")
    assert offenders == [], f"وسيط date_source بقيمة افتراضية: {offenders}"


def test_every_insert_call_names_its_source() -> None:
    """نداء يُدخل صفاً بلا مصدر يعود إلى افتراضي محذوف، فيُسقط الفحص."""
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    assert calls_without_source(tree) == [], (
        f"نداء _insert_entry بلا date_source: {calls_without_source(tree)}"
    )


def test_every_insert_site_has_a_written_verdict() -> None:
    """موقع جديد بلا حكم يسقط الفحص، وموقع اختفى وبقي سطره يسقطه أيضاً."""
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    found = {name for name, _line in insert_sites(tree)}
    assert found == set(INSERT_SITES), (
        f"مواقع بلا حكم: {sorted(found - set(INSERT_SITES))}،"
        f" وأحكام لمواقع لم تبقَ: {sorted(set(INSERT_SITES) - found)}"
    )


def test_a_call_belongs_to_its_innermost_function() -> None:
    """النداء داخل دالة داخل دالة: يُنسب إلى الداخلية وحدها."""
    source = (
        "class X:\n"
        "    def outer(self):\n"
        "        def inner():\n"
        "            self._insert_entry('a', 1, date_source='name')\n"
        "        inner()\n"
    )
    names = [name for name, _line in insert_sites(ast.parse(source))]
    assert names == ["inner"], names


def test_the_guard_catches_a_default_and_a_bare_call() -> None:
    """حارس لا يفشل أبداً ليس حارساً: الشكلان يُمسكان على ملف مصغّر."""
    source = (
        "class X:\n"
        "    def _insert_entry(self, rel, date, date_source: str = 'name'):\n"
        "        pass\n"
        "    def caller(self):\n"
        "        self._insert_entry('a', 1)\n"
    )
    tree = ast.parse(source)
    offenders = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(
            argument.arg == "date_source" and default is not None
            for argument, default in zip(
                node.args.args,
                [None] * (len(node.args.args) - len(node.args.defaults))
                + list(node.args.defaults),
                strict=False,
            )
        )
    ]
    assert offenders == ["_insert_entry"], offenders
    assert len(calls_without_source(tree)) == 1, "النداء العاري لم يُمسك"


# ---------------------------------------------------------------------------
# الشكل الثاني للإدخال: نصّ SQL يكتب في items مباشرة.
#
# الحارس أعلاه يمسك النداءات على ``_insert_entry`` وحدها. فإدخال مكتوب بنصّ
# SQL لا يراه، ولو كتب عمود المصدر بقيمة من عنده. وهذا سؤال يُسأل عنه المسار
# الجديد (add.py): هل الحارس يشمله؟ يشمله لأنه يمرّ بـ``add_image``، لكن
# الشكل الآخر كان خارج نظره.
# ---------------------------------------------------------------------------

# كل نصّ SQL يُدخل في items، والدالة التي تملكه (أبعد دالة تحيط، لا أقربها:
# ``import_one`` اسم يتكرّر في مسارين، فنُسب النصّ إلى الطريقة التي كتبته).
RAW_INSERT_SITES = {
    "_insert_entry": "الكاتب الواحد لصفّ جديد: يمرّر المصدر صريحاً، ويحرسه الفحص أعلاه",
    "_migrate_legacy": "ترقية من library.json: المصدر غير معروف فيُترك NULL عمداً",
}


def _outermost_function(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.AST | None:
    """أبعد دالة تحيط بالعقدة: صاحب النصّ، لا المساعد الداخلي."""
    owner: ast.AST | None = parents.get(node)
    outermost: ast.AST | None = None
    while owner is not None:
        if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            outermost = owner
        owner = parents.get(owner)
    return outermost


def raw_item_inserts(tree: ast.AST) -> list[tuple[str, int]]:
    """(اسم الدالة المالكة، السطر) لكل نصّ SQL يُدخل في جدول items."""
    parents = enclosing_functions(tree)
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        text = " ".join(node.value.upper().split())
        if "ITEMS_FTS" in text or "INTO ITEMS" not in text:
            continue
        if not text.split("INTO ITEMS", 1)[1].startswith(("(", " (")):
            continue
        owner = _outermost_function(node, parents)
        found.append((getattr(owner, "name", "<module>"), node.lineno))
    return found


def test_every_raw_insert_into_items_has_a_written_verdict() -> None:
    """نصّ SQL جديد يكتب في items بلا حكم يُسقط الفحص."""
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    found = {name for name, _line in raw_item_inserts(tree)}
    assert found == set(RAW_INSERT_SITES), (
        f"مواضع إدخال بنصّ SQL بلا حكم: {sorted(found - set(RAW_INSERT_SITES))}،"
        f" وأحكام لمواضع لم تبقَ: {sorted(set(RAW_INSERT_SITES) - found)}"
    )


def test_the_raw_guard_sees_a_new_insert_and_ignores_the_search_table() -> None:
    """حارس لا يفشل أبداً ليس حارساً: الشكل يُمسك، وفهرس البحث ليس إدخالاً."""
    source = (
        "class X:\n"
        "    def somewhere(self):\n"
        "        def helper():\n"
        "            self.conn.execute('INSERT INTO items(rel_path) VALUES(?)')\n"
        "        helper()\n"
        "    def search(self):\n"
        "        self.conn.execute('INSERT INTO items_fts(rowid) VALUES(?)')\n"
    )
    found = raw_item_inserts(ast.parse(source))
    assert found == [("somewhere", 4)], found


def test_two_helpers_with_the_same_name_are_told_apart_by_their_owner() -> None:
    """ضابط لاختيار الأبعد: الحارس يعتمد عليه، فليُختبر هو نفسه.

    ``import_one`` اسم يتكرّر في مسار الاستيراد وفي ترقية library.json. ولو
    نُسب النصّ إلى أقرب دالة تحيطه، صار للنصّين اسم واحد، فصار الحكم على اسم
    لا على موضع: نصّ جديد في مساعد آخر بالاسم نفسه كان يمرّ بلا اعتراض.
    """
    source = (
        "class X:\n"
        "    def import_folder(self):\n"
        "        def import_one(pair):\n"
        "            self.conn.execute('INSERT INTO items(rel_path) VALUES(?)')\n"
        "        return import_one\n"
        "    def _migrate_legacy(self):\n"
        "        def import_one(pair):\n"
        "            self.conn.execute('INSERT OR REPLACE INTO items(rel_path) VALUES(?)')\n"
        "        return import_one\n"
    )
    found = raw_item_inserts(ast.parse(source))
    assert [name for name, _line in found] == ["import_folder", "_migrate_legacy"], found
