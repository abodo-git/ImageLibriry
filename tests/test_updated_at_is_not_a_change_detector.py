"""حراسة: ``updated_at`` يُكتب ولا يُقارن، لأنه بدقة الثانية.

الساعة تُكتب بـ``timespec="seconds"`` (core.py:3395)، فكتابتان في الثانية نفسها
تعطيان القيمة نفسها. فمن يستعمل العمود مكتشفَ تغيير - «هل تغيّر شيء؟» أو
«أعطني ما بعد هذا الوقت» - يفوت التغيير الثاني، ويعيد رقمًا قديمًا بثقة.

قيس ذلك في مسبار 13:24: مفتاح مخزن مبني على ``max(updated_at)`` لم يتحرّك بعد
تصحيح تاريخ وقع في الثانية نفسها التي سبقته، وكان سيعيد العدد القديم - وهو
العيب الذي أصلحه 0882567.

والحارس نصّي لا سلوكي: اختبار سلوكي يمرّ على الكتابة التي يتذكّرها كاتبه،
والكتابة التي تتسلّل لا يراها. هذا يقرأ الشيفرة ويسأل عن كل استعمال.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [ROOT / "core.py", *sorted((ROOT / "ui").glob("*.py")), ROOT / "thumbs.py"]
# استعمالات تجعل العمود مكتشف تغيير: مقارنة، أو ترتيب، أو تجميع بأقصى قيمة
READ_PATTERNS = (
    re.compile(r"updated_at\s*(?:>=|<=|!=|<>|>|<)\s*\?"),
    re.compile(r"max\s*\(\s*updated_at", re.IGNORECASE),
    re.compile(r"ORDER\s+BY[^\"']*updated_at", re.IGNORECASE),
    re.compile(r"WHERE[^\"']*updated_at\s*(?:>=|<=|!=|<>|>|<|=)", re.IGNORECASE),
)


def offenders(path: Path) -> list[str]:
    found: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if "updated_at" not in line.lower():
            continue
        for pattern in READ_PATTERNS:
            if pattern.search(line):
                found.append(f"{path.name}:{number}: {line.strip()[:90]}")
                break
    return found


def test_updated_at_is_never_read_as_a_change_detector() -> None:
    problems: list[str] = []
    for path in SOURCES:
        problems.extend(offenders(path))
    assert problems == [], (
        "updated_at بدقة الثانية استُعمل مكتشفَ تغيير (يفوت كتابتين في الثانية):\n"
        + "\n".join(problems)
    )


def test_the_guard_catches_a_comparison(tmp_path: Path) -> None:
    """حارس لا يفشل أبداً ليس حارساً."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        'Q = "SELECT rel_path FROM items WHERE updated_at > ?"\n'
        'R = "SELECT max(updated_at) FROM items"\n'
        'S = "UPDATE items SET updated_at = ? WHERE rel_path = ?"\n',
        encoding="utf-8",
    )
    found = offenders(bad)
    assert len(found) == 2, found
