"""الشريط قال «وقصّتها محفوظة»: القصّ هو `قصّ`، و«قصّة» حكاية.

قيس (22:57): شريط «ملفاتها مفقودة من Data» يقول «واسمها وتاريخها وقصّتها
محفوظة». والقصّ في هذا البرنامج `قصّ` (كما في `ui/base.py` «بياناته وقصّه
ودورانه»، وفي شاشة التفاصيل «اسمها وتاريخها وقصّها»)، و«قصّة» كلمة أخرى.
فتاء مربوطة واحدة تقلب الجملة إلى «واسمها وتاريخها وحكايتها محفوظة» في أول
شريط يراه من فقد صورة.

والفحص يقرأ نصوص الواجهة كلها لا السطر الذي أُصلح: الكلمة الخطأ تعود من أي
موضع جديد تكتب فيه.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# «قصّة» و«قصّتها» وكل ما بُني عليهما: القصّ يُكتب بلا تاء مربوطة.
WRONG = re.compile(r"قصّ[ ةت]?ة|قصّتها")
SOURCES = sorted((ROOT / "ui").glob("*.py")) + [ROOT / "core.py"]


def offenders(sources: dict[str, str]) -> list[str]:
    found: list[str] = []
    for name, text in sources.items():
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                match = WRONG.search(node.value)
                if match:
                    found.append(f"{name}:{node.lineno}: {match.group(0)}")
    return found


def test_the_guard_catches_the_word_it_hunts() -> None:
    """الضابط: الجملة القديمة تُسقط، والصحيحة تمرّ."""
    assert offenders({"x.py": 'x = "واسمها وتاريخها وقصّتها محفوظة"'}) == [
        "x.py:1: قصّتها"
    ]
    assert offenders({"x.py": 'x = "بياناته وقصّه ودورانه"'}) == []


def test_the_guard_reads_the_ui() -> None:
    assert len(SOURCES) >= 18, len(SOURCES)
    total = sum(len(path.read_text(encoding="utf-8")) for path in SOURCES)
    assert total > 200_000, total


def test_no_ui_text_calls_the_crop_a_story() -> None:
    sources = {path.name: path.read_text(encoding="utf-8") for path in SOURCES}
    assert not offenders(sources), "نصّ يقول «قصّة» بدل «قصّ»: " + "، ".join(
        offenders(sources)
    )
