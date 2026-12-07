"""كل عدد في التطبيق يُكتب بصيغة عربية، والقاعدة تُفحص على كل الوحدات.

"1 صورة" و"3 معاينة" و"2 ملفات" الخطأ واحد: رقم بجانب مفرد. الشاشات التي
تُصلَح واحدة واحدة تعود إلى الخطأ عند أول نص جديد، فالفحص هنا يمشي على كل
نص يراه المستخدم ويطالب بأن يمر العدّ من دالة عدّ.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from core import arabic_count, file_count, group_count, photo_count, preview_count, result_count
from ui.labels import files_label, size_label

ROOT = Path(__file__).resolve().parent.parent
APP_MODULES = [ROOT / "core.py", ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]

# الأسماء المعدودة التي لا يصح أن يلتصق بها رقم منسوخ في نص
COUNTED = (
    "صورة|صور|صورتين|ملف|ملفات|ملفاً|معاينة|معاينات|مجموعة|مجموعات"
    "|نتيجة|نتائج|دقيقة|دقائق|ثانية|ثوان|ساعة|ساعات|يوم|أيام|مجلد|مجلدات|نسخة|نسخ"
)
BARE_NUMBER = re.compile(rf"(?:\{{[^{{}}]*\}}|[0-9٠-٩])\s*(?:{COUNTED})\b")


def _user_visible_strings(path: Path) -> list[tuple[int, str]]:
    """كل النصوص في الوحدة عدا التوثيق: النص الظاهر وحده هو ما يُفحص."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            found.append((node.lineno, ast.unparse(node)))
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            found.append((node.lineno, node.value))
    return found


@pytest.mark.parametrize("module", APP_MODULES, ids=lambda path: path.name)
def test_no_screen_writes_a_digit_beside_a_counted_noun(module: Path) -> None:
    offenders = [
        f"{module.name}:{line}: {text}"
        for line, text in _user_visible_strings(module)
        if BARE_NUMBER.search(text)
    ]
    assert not offenders, "عدد بجانب مفرد، مرّره على دالة عدّ:\n" + "\n".join(offenders)


def test_every_counted_noun_has_its_four_forms() -> None:
    """كل معدود: صفر ومفرد واثنان وجمع قلة وجمع كثرة، ومعها الوحدات."""
    assert photo_count(0) == "لا صور"
    assert photo_count(1) == "صورة واحدة"
    assert photo_count(2) == "صورتان"
    assert photo_count(3) == "3 صور"
    assert photo_count(11) == "11 صورة"
    assert photo_count(2, accusative=True) == "صورتين"
    assert result_count(1) == "نتيجة واحدة"
    assert result_count(3) == "3 نتائج"
    assert result_count(11) == "11 نتيجة"
    assert file_count(0) == "لا ملفات"
    assert file_count(1) == "ملف واحد"
    assert file_count(2) == "ملفان"
    assert file_count(5) == "5 ملفات"
    assert file_count(15) == "15 ملفاً"
    assert preview_count(1) == "معاينة واحدة"
    assert preview_count(2) == "معاينتان"
    assert preview_count(3) == "3 معاينات"
    assert preview_count(12) == "12 معاينة"
    assert group_count(1) == "مجموعة واحدة"
    assert group_count(2) == "مجموعتان"
    assert group_count(4) == "4 مجموعات"
    assert group_count(20) == "20 مجموعة"
    assert arabic_count(7, one="x", two="y", few="z", many="w") == "7 z"


def test_files_label_is_the_same_rule_as_file_count() -> None:
    for count in (0, 1, 2, 3, 11, 100, 101):
        assert files_label(count) == file_count(count)


def test_size_units_take_the_singular_form_too() -> None:
    """الوحدة معدودة: "1 بايت" و"1 كيلوبايت" مثل "1 صورة"."""
    assert size_label(1) == "بايت واحد"
    assert size_label(512) == "512 بايت"
    assert size_label(1024) == "كيلوبايت واحد"
    assert size_label(2048) == "2 كيلوبايت"
    assert size_label(1024 * 1024) == "ميجابايت واحد"
    assert size_label(int(1.5 * 1024 * 1024)) == "1.5 ميجابايت"
