"""الرقم في وعدٍ رقمُ صور المكتبة، لا عدد صفوف الجدول.

قيس (00:16): `signature_count` كان يعدّ `items WHERE colour IS NOT NULL` بلا
نظر إلى الحالة، فصورة ذهب ملفها تُعدّ: 3 بصمات مقابل صورتين في المكتبة.
والحوار الذي يقرأه يقول «ستُمسح بصمة اللون لـ3 صور، وتُعاد في الخلف: تقدير
كذا» — وعدٌ بعمل على صورة ليست هناك، وتقدير منتفخ. وهو الصنف نفسه الذي أُغلق
في القرار 79 من جهة العرض، وهنا من جهة العدّ.

والفحص يقيس العدّادات التي تُقال للمستخدم على مكتبة فيها صورة ذهب ملفها، ثم
يقرأ شيفرة `core.py` ويطلب من كل عدّاد على `items` أن يذكر الحالة في شرطه —
فعدّاد جديد بلا شرط يمرّ على هذا الفحص.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from PIL import Image

from core import Library

ROOT = Path(__file__).resolve().parent.parent
# عدّاد على items بلا ذكر للحالة: يعدّ صفوفاً لا صوراً.
COUNTER = re.compile(r"count\(\*\)[^\"']*FROM items", re.IGNORECASE)
EXEMPT = {
    # عدّاد داخلي لكل الصفوف عمداً: تقرير السلامة يقارن الفهرس بالقرص،
    # فالصفّ الغائب ملفه جزء من المقارنة لا خارجها.
    "integrity_report",
    "summary_counts",
    # فحص «هل الفهرس مبنيّ»: كل الصفوف، ولا يُقال رقمه للمستخدم.
    "ensure_search_index",
    # عدّ ما مُحي فعلاً من البصمات: البيان عن عمل وقع (وقد وقع على الصفّ
    # الغائب ملفه أيضاً)، لا وعداً بعدد صور.
    "set_colour_grid",
}


def build(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for index in range(3):
        Image.new("RGB", (80, 60), (20 * index + 10, 40, 90)).save(
            folder / f"p{index}.jpg"
        )
    library = Library(root=tmp_path)
    library.fill_missing_colours()
    return library


def test_the_promised_count_drops_a_photo_whose_file_is_gone(tmp_path: Path) -> None:
    library = build(tmp_path)
    try:
        assert library.signature_count() == 3
        (tmp_path / "Data" / "a" / "p0.jpg").unlink()
        library.scan()
        assert library.count("ok") == 2
        assert library.signature_count() == 2, "الوعد يعدّ صورة ليست في المكتبة"
    finally:
        library.close()


def test_every_counter_on_items_mentions_the_status() -> None:
    source = (ROOT / "core.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    offenders: list[str] = []

    def walk(node: ast.AST, path: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            name = getattr(child, "name", None)
            nested = path + ((name,) if isinstance(child, ast.FunctionDef) else ())
            if isinstance(child, ast.FunctionDef) and name and name not in EXEMPT:
                # الشرط قد يأتي من `_where` (تصنيف + بحث + استثناءات + حالة):
                # النصّ الخام لا يذكره، والدالة تذكره بالنداء.
                builds_where = any(
                    isinstance(inner, ast.Attribute) and inner.attr == "_where"
                    for inner in ast.walk(child)
                )
                for inner in ast.walk(child):
                    if (
                        isinstance(inner, ast.Constant)
                        and isinstance(inner.value, str)
                        and COUNTER.search(inner.value)
                        and "status" not in inner.value
                        and not builds_where
                    ):
                        offenders.append(f"{'.'.join(nested)}: {inner.value[:60]}")
            walk(child, nested)

    walk(tree, ())
    assert not offenders, "عدّادات تعدّ صفوفاً لا صوراً: " + "، ".join(offenders)
