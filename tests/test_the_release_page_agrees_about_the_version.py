"""صفحة النسخة القادمة وصفت رقماً لم يبقَ، وطلبت قراراً اتُّخذ.

قيس (22:32): قسم «الشيء الوحيد الباقي ليُحسم قبل الوسم» في
`docs/next-release.md` يقول إن الرقم مكتوب بيد في مكانين (`version.VERSION =
"0.1.39"` و`core.APP_VERSION = "0.1.46"`)، وإن قراراً ينتظر. والرقم صار من
مصدر واحد قبل ذلك (`1e3c1d6`): `version.VERSION` يقرأه من `version_build.py`
الذي يكتبه سير البناء من اسم الوسم، و`core.APP_VERSION = version.VERSION`. فبقي
القسم يطلب قراراً اتُّخذ، ويقول لصاحب المكتبة إن بناء اليوم يحمل رقماً غير رقم
النشرة — وهو ما يقرأه قبل الوسم.

والفحص يقيس اتفاق الصفحة مع الكود، لا نصّاً بعينه: الصفحة تسمّي الآلية
(`version_build`)، والكود يقرأ منها، وسير البناء يكتبها من الوسم.
"""

from __future__ import annotations

import re
from pathlib import Path

import core
import version

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "next-release.md"
WORKFLOW = ROOT / ".github" / "workflows" / "windows.yml"

# رقم مكتوب بيد يُقدَّم على أنه الرقم الحالي: `VERSION = "0.1.39"` أو مثله.
HAND_WRITTEN = re.compile(r'VERSION\s*=\s*"?\d+\.\d+')


def test_the_code_reads_the_version_from_one_place() -> None:
    assert core.APP_VERSION == version.VERSION


def test_the_build_writes_the_version_from_the_tag() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "version_build.py" in workflow, "سير البناء لا يكتب رقم النسخة"
    assert "refs/tags/" in workflow, "سير البناء لا يقرأ الوسم"


def test_the_page_describes_that_mechanism_not_a_hand_written_number() -> None:
    page = PAGE.read_text(encoding="utf-8")
    assert "version_build" in page, "الصفحة لا تسمّي آلية رقم النسخة"
    assert not HAND_WRITTEN.search(page), (
        "الصفحة تقول إن الرقم مكتوب بيد: " + repr(HAND_WRITTEN.search(page).group(0))
    )
