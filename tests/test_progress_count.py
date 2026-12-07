"""سطر التقدّم «14 من 40» يُقرأ من اليمين: 14 ثم «من» ثم 40.

بدون عزل اتجاهي يعرض Flutter الرقمين معكوسين في نص عربي، فيقرأ المستخدم
"من 40 14". الاختبار يثبّت العزل نفسه، ويثبّت أن كل سطر تقدّم يمرّ به.
"""

from __future__ import annotations

from core import progress_count

RLE = "\u202b"
PDI = "\u202c"


def test_progress_count_is_isolated() -> None:
    assert progress_count(14, 40) == f"{RLE}14 من 40{PDI}"


def test_progress_count_keeps_both_numbers_in_order() -> None:
    text = progress_count(3, 7)
    assert "3 من 7" in text
    assert text.index("3") < text.index("7")


def test_no_ui_line_builds_its_own_count() -> None:
    """القاعدة: لا يُكتب «{done} من {total}» في واجهة، بل يُمرّ بالدالة."""
    import pathlib

    offenders = []
    for path in pathlib.Path("ui").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        for number, line in enumerate(source.splitlines(), 1):
            if "{done} من {total}" in line and "progress_count" not in line:
                offenders.append(f"{path}:{number}")
    assert offenders == []
