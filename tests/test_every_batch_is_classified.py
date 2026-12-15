"""قاعدة: كل دفعة في الكود مصنَّفة — مقيسة، أو معفاة بسبب مكتوب.

حدّ الجدول في `test_every_batch_skips_a_gone_file.py` كان «دفعة جديدة لا تُقاس
حتى يتذكّر أحد إضافتها» — والتذكّر ليس قاعدة. هذا الملف يعدّ الدفعات من الكود
نفسه: يقرأ كل نداء لـ``run_batch`` (المحرّك الذي تمشي عليه كل دفعة) ويطلب أن
يكون كل موضع إما:

- **مقيساً**: له صفّ في جدول الغائب (فالقاعدة تُقاس عليه فعلاً)، أو
- **معفى**: بسبب مكتوب هنا يقول لماذا لا تنطبق عليه.

دفعة جديدة في الكود تُسقط هذا الاختبار باسمها، ودفعة اختفت تُسقطه أيضاً حتى
يُصحَّح الجدول. والقاعدة تُعدّ، لا تُتذكّر.
"""

from __future__ import annotations

import ast
from pathlib import Path

import test_every_batch_skips_a_gone_file as table

ROOT = Path(__file__).resolve().parent.parent

# موضع النداء (الملف، الدالة) ← اسم الصفّ في جدول الغائب.
COVERED: dict[tuple[str, str], str] = {
    ("core.py", "rotate_entries"): "تدوير",
    ("core.py", "export_entries"): "تصدير",
    ("core.py", "trash_entries"): "حذف إلى السلة",
    ("core.py", "correct_dates"): "تصحيح التاريخ",
    ("core.py", "rename_category"): "إعادة تسمية التصنيف",
    ("library.py", "_move_selection_to"): "نقل إلى تصنيف",
}

# موضع النداء ← لماذا لا تنطبق عليه قاعدة الغائب.
EXEMPT: dict[tuple[str, str], str] = {
    ("core.py", "_import_pairs"): "الملفات تأتي من خارج المكتبة ولا صفّ لها بعد",
    ("core.py", "fill_missing_colours"): "توقيع لون للعرض؛ الغائب لا لون له ولا سطر نتيجة للمستخدم",
    ("core.py", "_migrate_legacy"): "ترحيل مكتبة قديمة، لا فعل مستخدم",
    ("core.py", "_scan"): "الفحص هو ما يعرف الغياب، فلا يُتخطّى فيه شيء",
    ("core.py", "empty_trash"): (
        "يزيل صفوف السلة وملفاتها؛ صفٌّ ملفه ذهب يُزال صفّه"
        " (قيس: deleted=1، failed=0)"
    ),
    ("core.py", "preview_stats"): "معاينات لا صور",
    ("core.py", "clear_previews"): "معاينات لا صور",
    ("core.py", "fill_missing_thumbs"): "بناء مصغرات؛ صورة غائبة ليست عطل مصغرة",
    ("dedupe.py", "_show_dedupe_review.confirm.work"): (
        "أعضاء ذهب ملفهم يُستبعدون قبل المراجعة (live paths)"
        "، والمجموعة المرفوضة تُسمّى"
    ),
    ("library.py", "_undo_batch_trash"): "تراجع يستعيد ما نُقل فعلاً (report.done)",
}

CLASSIFIED = {**COVERED, **EXEMPT}


def _sites_in(path: Path) -> set[tuple[str, str]]:
    """كل دالة في هذا الملف تنادي ``run_batch``، باسم الملف والدالة."""
    found: set[tuple[str, str]] = set()
    file_name = path.name
    tree = ast.parse(path.read_text(encoding="utf-8"))

    class Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.stack: list[str] = []

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name == "run_batch":
                found.add((file_name, ".".join(self.stack)))
            self.generic_visit(node)

    Visitor().visit(tree)
    return found


def batch_sites() -> set[tuple[str, str]]:
    """كل مواضع الدفعات في النواة والواجهة، مقروءة من الشجرة."""
    sites: set[tuple[str, str]] = set()
    for path in [ROOT / "core.py", *sorted((ROOT / "ui").glob("*.py"))]:
        sites |= _sites_in(path)
    return sites


def test_every_batch_site_is_classified() -> None:
    sites = batch_sites()
    unclassified = sorted(sites - set(CLASSIFIED))
    assert not unclassified, (
        "دفعات في الكود ليست في الجدول: "
        + "، ".join(f"{name}:{func}" for name, func in unclassified)
    )
    stale = sorted(set(CLASSIFIED) - sites)
    assert not stale, (
        "مصنَّفة ولم تعد موجودة: " + "، ".join(f"{name}:{func}" for name, func in stale)
    )


def test_every_covered_site_has_a_row_that_measures_it() -> None:
    missing = {
        site: row for site, row in COVERED.items() if row not in table.BATCHES
    }
    assert not missing, f"صفوف مقيسة غير موجودة في الجدول: {missing}"


def test_every_exemption_gives_a_reason() -> None:
    empty = [site for site, reason in EXEMPT.items() if not reason.strip()]
    assert not empty, f"إعفاء بلا سبب: {empty}"
