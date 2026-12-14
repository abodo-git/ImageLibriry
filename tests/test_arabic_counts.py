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

from core import (
    arabic_count,
    category_count,
    event_count,
    file_count,
    group_count,
    photo_count,
    preview_count,
    result_count,
    spot_count,
)
from ui.labels import (
    COUNT_NOUN,
    NOUN_GENDER,
    VERB_GENDER,
    files_label,
    photo_verb,
    size_label,
    verb_for,
)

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


# ظروف قد تقع بين الفعل والعدد فيبقى الفعل هو الحاكم: "حُذفت نهائياً 3 صور".
ADVERBS = {"نهائياً", "فقط", "أيضاً"}


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
    return None


def _verb_before(text: str) -> str | None:
    """الفعل الذي يحكم العدد: آخر كلمة قبله، بعد إسقاط الظرف والعطف."""
    words = text.replace("،", " ").replace("؛", " ").replace(":", " ").split()
    while words and words[-1] in ADVERBS:
        words.pop()
    if not words:
        return None
    word = words[-1]
    if word.startswith("و") and word[1:] in VERB_GENDER:
        word = word[1:]
    return word if word in VERB_GENDER else None


def _gender_offenders(source: str, name: str) -> list[str]:
    """فعل لا يطابق جنس معدوده، أو فعل لُفّ على معدود آخر."""
    offenders: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.JoinedStr):
            continue
        values = node.values
        for index, value in enumerate(values):
            if not isinstance(value, ast.FormattedValue):
                continue
            counted = _call_name(value.value)
            if counted not in COUNT_NOUN:
                continue
            noun = COUNT_NOUN[counted]
            gender = NOUN_GENDER[noun]
            previous = values[index - 1] if index else None
            if isinstance(previous, ast.FormattedValue):
                helper = _call_name(previous.value)
                args = getattr(previous.value, "args", [])
                if helper in {"verb_for", "photo_verb"} and args:
                    first = args[0]
                    wrapped = "photo" if helper == "photo_verb" else None
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        wrapped = first.value
                    if wrapped is not None and wrapped != noun:
                        offenders.append(
                            f"{name}:{node.lineno}: فعل «{helper}» لمعدود آخر قبل {counted}"
                        )
                continue
            if not isinstance(previous, ast.Constant) or not isinstance(previous.value, str):
                continue
            verb = _verb_before(previous.value)
            if verb is None:
                continue
            if VERB_GENDER[verb] != gender:
                offenders.append(
                    f"{name}:{node.lineno}: «{verb}» قبل {counted} ({noun} {gender})"
                )
    return offenders


@pytest.mark.parametrize("module", APP_MODULES, ids=lambda path: path.name)
def test_every_count_takes_a_verb_of_its_nouns_gender(module: Path) -> None:
    offenders = _gender_offenders(module.read_text(encoding="utf-8"), module.name)
    assert not offenders, "فعل بجنس غير جنس معدوده:\n" + "\n".join(offenders)


def test_the_gender_check_catches_a_wrong_verb() -> None:
    """الحارس يُزرع فيه الخطأ: فعل مذكر لصورة، وفعل مؤنث لملف."""
    planted = 'x = f"حُذف {photo_count(3)}"\ny = f"حُذفت {file_count(3)}"\n'
    assert len(_gender_offenders(planted, "planted")) == 2
    good = (
        'x = f"{photo_verb(\'حُذف\')} {photo_count(3)}"\n'
        'y = f"حُذف {file_count(3)}"\n'
        'z = f"ستُحذف نهائياً: {photo_count(2)}"\n'
    )
    assert _gender_offenders(good, "planted") == []


def test_a_photo_takes_a_feminine_verb_for_every_count() -> None:
    """1 و2 و3 و11: الفعل مؤنث في الأربعة، لأن «صورة» مؤنثة."""
    assert f"{photo_verb('حُذف')} نهائياً {photo_count(1)}" == "حُذفت نهائياً صورة واحدة"
    assert f"{photo_verb('حُذف')} نهائياً {photo_count(2)}" == "حُذفت نهائياً صورتان"
    assert f"{photo_verb('حُذف')} نهائياً {photo_count(3)}" == "حُذفت نهائياً 3 صور"
    assert f"{photo_verb('حُذف')} نهائياً {photo_count(11)}" == "حُذفت نهائياً 11 صورة"
    assert f"و{photo_verb('نُقل')} {photo_count(2)} إلى السلة" == "ونُقلت صورتان إلى السلة"


def test_a_masculine_noun_keeps_the_masculine_verb() -> None:
    """«ملف» مذكر و«مجموعة» مؤنثة، والقاعدة واحدة تتبع المعدود."""
    assert f"{verb_for('file', 'اختفى')} {file_count(2)}" == "اختفى ملفان"
    assert f"{verb_for('file', 'اختفى')} {file_count(3)}" == "اختفى 3 ملفات"
    assert f"{verb_for('group', 'تعذّر')} {group_count(2)}" == "تعذّرت مجموعتان"
    assert f"{verb_for('group', 'تعذّر')} {group_count(3)}" == "تعذّرت 3 مجموعات"


def test_an_unknown_counted_noun_is_refused() -> None:
    with pytest.raises(KeyError):
        verb_for("folder_of_something", "نُقل")


# الأرقام في نصوص الواجهة لاتينية: 0-9. تاريخ القرار: 8 ديسمبر، بعد أن
# ظهرت صورتان لرقم واحد في نافذة واحدة. الرقم اللاتيني هو ما تُخرجه كل دوال
# العدّ والتواريخ، فالغيره يجعل النافذة تتكلم لغتين.
ARABIC_INDIC = re.compile(r"[\u0660-\u0669]")


@pytest.mark.parametrize("module", APP_MODULES, ids=lambda path: path.name)
def test_no_arabic_indic_digits_in_user_visible_text(module: Path) -> None:
    offenders = [
        f"{module.name}:{line}: {text}"
        for line, text in _user_visible_strings(module)
        if ARABIC_INDIC.search(text)
    ]
    assert not offenders, "أرقام هندية في نص يراه المستخدم:\n" + "\n".join(offenders)

# الظروف التي تنصب المعدود. والتثنية هي الفرق الوحيد: «بعد صورتين» لا «بعد
# صورتان»، وما فوق العشرة وما بين الثلاثة والعشرة واحد في الحالتين.
# ما ينصب المعدود أو يجرّه: «بعد صورتين»، «من صورتين»، «إلى صورتين». والتثنية
# هي الفرق الوحيد في كل هذه المواضع، وما فوق العشرة وما بين الثلاثة والعشرة
# واحد في الحالتين.
ACCUSATIVE_ADVERBS = (
    "بعد",
    "قبل",
    "دون",
    "نحو",
    "من",
    "إلى",
    "في",
    "على",
    "عن",
    "مع",
    "بين",
    "لدى",
    "عند",
)


def _accusative_offenders(source: str, name: str) -> list[str]:
    """عدد بعد ظرف نصب بلا ``accusative=True``: «بعد صورتان» خطأ."""
    offenders: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.JoinedStr):
            continue
        for index, value in enumerate(node.values):
            if not isinstance(value, ast.FormattedValue):
                continue
            call = value.value
            counted = _call_name(call)
            if counted not in COUNT_NOUN:
                continue
            if any(kw.arg == "accusative" for kw in getattr(call, "keywords", [])):
                continue
            previous = node.values[index - 1] if index else None
            if not isinstance(previous, ast.Constant) or not isinstance(
                previous.value, str
            ):
                continue
            words = previous.value.replace("،", " ").replace("؛", " ").split()
            if words and words[-1] in ACCUSATIVE_ADVERBS:
                offenders.append(
                    f"{name}:{node.lineno}: «{words[-1]}» قبل {counted} بلا accusative"
                )
    return offenders


COUNTED_FUNCTIONS = (
    photo_count,
    file_count,
    group_count,
    result_count,
    preview_count,
    category_count,
    spot_count,
    event_count,
)


@pytest.mark.parametrize("counted", COUNTED_FUNCTIONS, ids=lambda fn: fn.__name__)
def test_every_counter_has_its_accusative_two(counted) -> None:
    """كل عدّاد يعرف تثنيته المنصوبة، وإلا كتب «بعد ملفان» في موضع نصب."""
    nominative = counted(2)
    accusative = counted(2, accusative=True)
    assert nominative.endswith("ان"), nominative
    assert accusative.endswith("ين"), accusative
    assert nominative[:-2] == accusative[:-2]
    # وما عدا الاثنتين لا يتغيّر بالحالة، فلا يُطلب من كل موضع أن يمرّر العلم.
    for count in (0, 1, 3, 10, 11, 100):
        assert counted(count) == counted(count, accusative=True), count


@pytest.mark.parametrize("module", APP_MODULES, ids=lambda path: path.name)
def test_every_count_after_an_accusative_adverb_is_accusative(module: Path) -> None:
    offenders = _accusative_offenders(module.read_text(encoding="utf-8"), module.name)
    assert not offenders, "عدد منصوب بلا accusative:\n" + "\n".join(offenders)


def test_the_accusative_check_catches_the_bug() -> None:
    """الحارس يُزرع فيه الخطأ: «بعد صورتان» في رسالة إيقاف."""
    planted = 'x = f"أُوقف الاستيراد بعد {photo_count(2)} من {photo_count(6)}"\n'
    # موضعان في السطر الواحد: بعد «بعد» وبعد «من». كلاهما يُبلَّغ، لا الأول وحده.
    assert len(_accusative_offenders(planted, "planted")) == 2
    good = (
        'x = f"أُوقف الاستيراد بعد {photo_count(2, accusative=True)}'
        ' من {photo_count(6, accusative=True)}"\n'
    )
    assert _accusative_offenders(good, "planted") == []
    # الحارس يمشي على كل عدّاد لا على الصور وحدها: «بعد ملفان» خطأ كذلك.
    other = 'x = f"تعذّر النقل بعد {file_count(2)}"\n'
    assert _accusative_offenders(other, "planted") == [
        "planted:1: «بعد» قبل file_count بلا accusative"
    ]
