"""قاعدة: ثابت مُعرَّف ولا يُستعمل هو وعد لم يُنفَّذ — يُعدّ لا يُتذكّر.

قيس (10:38): ``ui/justified.py`` كان يعرّف ``MAX_LAST_STRETCH = 1.0`` وتعليقه
يقول «نسبة العرض التي يقبلها الصف الأخير قبل أن يُترك قصيراً بدل أن يتمدد»،
ولا موضع في البرنامج يقرأه: القاعدة غير منفَّذة، والثابت يوهم أنها كذلك.
وهذا نفس صنف ``TRUNCATED`` في سجل الفشل (قرار 46): علامة مكتوبة لا تُقال.

والحارس يقرأ ملفات البرنامج (لا الاختبارات) بـ``ast``، ويعدّ لكل ثابت في
مستوى الوحدة مراجعَه في البرنامج والاختبارات، ويسقط على ما لا مرجع له.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# إعفاءات بأسبابها: ثابت يُستعمل بغير اسمه (getattr مثلاً) فيُعفى هنا.
EXEMPT: dict[str, str] = {}


def program_files() -> list[Path]:
    files = [ROOT / "core.py", ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]
    files += sorted(
        path
        for path in ROOT.glob("*.py")
        if path.name not in ("core.py", "main.py")
    )
    return files


def constants_in(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", target.id):
                names.append(target.id)
    return names


WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def unused_constants(texts: dict[Path, str]) -> list[str]:
    """الثوابت التي لا مرجع لها: مرور واحد يعدّ الأسماء في نصّ الشجرة كله."""
    counts: dict[str, int] = {}
    for text in texts.values():
        for word in WORD.findall(text):
            counts[word] = counts.get(word, 0) + 1
    defined: dict[str, Path] = {}
    for path, text in texts.items():
        if path.name.startswith("test_"):
            continue
        for name in constants_in(ast.parse(text)):
            defined.setdefault(name, path)
    return [
        f"{where.name} {name}"
        for name, where in defined.items()
        if counts.get(name, 0) <= 1  # تعريفه وحده
    ]


def all_texts() -> dict[Path, str]:
    files = program_files() + sorted((ROOT / "tests").glob("*.py"))
    return {path: path.read_text(encoding="utf-8") for path in files}


def test_the_guard_catches_a_constant_nobody_reads() -> None:
    """الضابط: ثابت بلا مرجع يسقط، ومقروء يمرّ."""
    planted = {
        Path("ui/theme.py"): "UNUSED_THING = 1.0\n",
        Path("ui/other.py"): "from ui.theme import USED_THING\n",
    }
    assert unused_constants(planted) == ["theme.py UNUSED_THING"]
    read = {
        Path("ui/theme.py"): "USED_THING = 1.0\n",
        Path("ui/other.py"): "x = USED_THING\n",
    }
    assert unused_constants(read) == []


def test_the_guard_reads_the_program() -> None:
    files = program_files()
    assert len(files) >= 12, len(files)
    names = {
        name
        for path in files
        for name in constants_in(ast.parse(path.read_text(encoding="utf-8")))
    }
    # ثوابت معروفة، فالحارس يقرأ الشجرة فعلاً.
    assert "MAX_BYTES" in names or "THUMB_FIT_JUSTIFIED" in names


def test_no_constant_is_defined_and_never_used() -> None:
    offenders = [
        entry for entry in unused_constants(all_texts()) if entry.split()[-1] not in EXEMPT
    ]
    assert not offenders, "ثابت معرَّف ولا يُقرأ: " + "، ".join(offenders)


def test_every_exemption_has_a_reason() -> None:
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"
