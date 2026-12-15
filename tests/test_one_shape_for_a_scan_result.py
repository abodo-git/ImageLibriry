"""شكل واحد لتقرير الفحص في كل موضع: الشاشة، والإعدادات، وبدء التشغيل.

قيس قبل الإصلاح: موضعان يقولان نتيجة الفحص بصيغتين — «تم الفحص: قُرئت N…» في
الشاشة، و«تم التحديث: أضيفت N» في الإعدادات عند بدء التشغيل. والخبر واحد،
والقارئ واحد، فالشكل واحد.
"""

from __future__ import annotations

import re
from pathlib import Path

from core import ScanReport
from ui.base import scan_result_sentence

ROOT = Path(__file__).resolve().parent.parent


def test_the_sentence_says_read_then_added_then_changed() -> None:
    said = scan_result_sentence(0, ScanReport(checked=3, planned=3))
    assert said == "تم الفحص: قُرئت 3 صور، ولم يُضَف شيء، ولم يتغيّر شيء", said

    said = scan_result_sentence(1, ScanReport(checked=4, planned=4, added=1))
    assert "قُرئت 4 صور" in said and "أُضيفت صورة واحدة" in said, said

    said = scan_result_sentence(0, ScanReport(checked=3, planned=3, changed=2))
    assert "تغيّر محتوى صورتين" in said, said

    # «ناقص» يعني مجلداً أو عنصراً لم يُقرأ: هكذا يُشتقّ ``partial``.
    partial = ScanReport(checked=1, planned=5, unreadable_dirs=["a"])
    assert partial.partial is True
    said = scan_result_sentence(0, partial)
    assert "قُرئت صورة واحدة من 5 صور" in said, said
    assert "لم تُفحص المكتبة كلها" in said, said


def scanned_paths() -> list[Path]:
    """كل ملف قد يكتب خبر فحص: الواجهة، وجذر المشروع (فيه الإقلاع).

    كان الحارس يقرأ ``ui/`` وحدها، فنجت في ``main.py`` صيغة للخبر نفسه
    أُزيلت من الشاشة، وقالها الفحص في الإقلاع (قيس 05:33).
    """
    return sorted(ROOT.glob("ui/*.py")) + sorted(ROOT.glob("*.py"))


def test_the_guard_reads_the_startup_module_too() -> None:
    """نطاق الحارس نفسه يُعدّ: ملف الإقلاع داخل ما يُقرأ."""
    names = [path.name for path in scanned_paths()]
    assert "main.py" in names, names


def test_no_place_writes_its_own_scan_sentence() -> None:
    """لا صيغة ثانية في الكود: كل موضع ينادي الدالة المشتركة."""
    offenders: list[str] = []
    for path in scanned_paths():
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if re.search(r"تم التحديث: أضيفت|تم الفحص: لا صور جديدة", line):
                offenders.append(f"{path.name}:{number}")
    assert not offenders, offenders
