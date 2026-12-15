"""قاعدة: صفحة «ما يفعله كل زرّ» تسمّي الأزرار التي على الشاشة.

قيس (17:51): أربعة صفوف في `docs/ui-actions.md` كانت تسمّي أزرارًا لا وجود
لها بهذا الاسم — «حفظ القصّ» والزرّ «حفظ المصغرة»، و«ربط التكرارات» والزرّ
«ربط»، و«إخفاء المصغّرة» والوضع ثلاثة أزرار «مقصوص»/«صفوف»/«كامل»، و«إعادة
فحص المصغرات» والزرّ «أعد صناعة المصغرات». فمن يقرأ الصفحة ليعرف ما يفعله زرّ
يبحث عن اسم ليس على الشاشة.

والحارس يقرأ الصفحة ويطلب لكل اسم بين «» في العمود الأول أن يكون موجودًا في
`ui/`، وإلا سمّاه بصفّه. والإعفاء للأسماء التي ليست أزرارًا (وصف طريق، أو نصّ
في نافذة نظام) بسبب مكتوب.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "ui-actions.md"
QUOTED = re.compile(r"«([^»]+)»")

# أسماء ليست أزرارًا في كودنا: سبب مكتوب لكل واحد.
EXEMPT: dict[str, str] = {
    "اختر مجلدًا": "نصّ نافذة اختيار المجلد في النظام، لا زرّ لنا؛ والكود يكتبه بألف: اختر مجلداً",
    "اختبار ذاتي": "سجلّ الاختبار الذاتي: العمل عليه موقوف بطلب صاحبه، والصفحة تصفه لا تسمّي زرًّا",
}


def labels() -> list[tuple[str, str]]:
    """(الصفّ، الاسم) لكل اسم بين «» في العمود الأول من جدول الصفحة."""
    found: list[tuple[str, str]] = []
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        first = cells[0]
        if not first or set(first) <= set("-: "):
            continue
        for name in QUOTED.findall(first):
            found.append((first, name))
    return found


def ui_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted((ROOT / "ui").glob("*.py"))
    )


def test_the_page_has_labels_to_check() -> None:
    """النطاق نفسه مقيس: صفحة بلا أسماء لا يقيسها حارس."""
    found = labels()
    assert len(found) >= 30, len(found)


def test_every_named_button_exists_on_a_screen() -> None:
    text = ui_text()
    missing = [
        f"{row}: «{name}»"
        for row, name in labels()
        if name not in text and name not in EXEMPT
    ]
    assert not missing, "أسماء في الصفحة ليست على أي شاشة: " + "، ".join(missing)


def test_every_exemption_has_a_reason_and_is_still_absent() -> None:
    text = ui_text()
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"
        assert name not in text, f"إعفاء لاسم صار على الشاشة: {name}"
