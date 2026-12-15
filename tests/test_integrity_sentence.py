"""جملة فحص المكتبة: كل ما عدّه التقرير يُقال، ولا يُدّعى اتفاقٌ كاذب.

«الفهرس والقرص متفقان: صورتان بلا خلل» كانت تُقال ومكتبة صاحبها ناقصة صورة
عرف الفهرس غيابها. الحكم ``clean`` لا يعدّ الصور المعروفة الغياب (ليست خللاً
جديداً)، والبند الذي كان يذكرها في الجملة لا يُبلغ أبداً: كل حقل يقرأه الحكم له
بند في القائمة، فالقائمة لا تفرغ إلا والحكم سليم - وقد عاد قبلها. فكانت الجملة
تعدّ الباقي وتسمّيه «بلا خلل».
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
from PIL import Image

from core import IntegrityReport, Library
from ui.base import integrity_sentence

# كل حقل يقرأه ``clean``، وما يجب أن يظهر في الجملة حين يكون غير فارغ: اسم
# أوّله، أو (للأعداد التي لا تُسمّى) نصّ غير جملة الاتفاق.
FIELD_EVIDENCE: dict[str, str | None] = {
    "missing": "اسم.jpg",
    "untracked": "اسم.jpg",
    "missing_in_trash": "اسم.jpg",
    "no_thumbnail": "اسم.jpg",
    "no_card": "اسم.jpg",
    "stale_derived": "اسم.jpg",
    "stale_settings": "اسم.jpg",
    "orphan_backups": "اسم.jpg",
    "unchecked": "اسم.jpg",
    "unmeasured": None,
    "unreadable": None,
    "lost_folders": None,
    "known_missing": "اسم.jpg",
    # ملف عاد إلى مكانه والفهرس ما زال يجهل عودته: يُقال باسمه.
    "returned": "اسم.jpg",
}


def report_with(**fields) -> IntegrityReport:
    report = IntegrityReport()
    report.rows = 3
    for name, value in fields.items():
        setattr(report, name, value)
    return report


def test_the_verdict_reads_no_field_the_sentence_does_not_know() -> None:
    """حقل جديد في ``clean`` بلا بند في الجملة يُسقط هذا الاختبار."""
    source = inspect.getsource(IntegrityReport.clean.fget)
    read = set(re.findall(r"self\.(\w+)", source))
    # كل ما يقرأه الحكم له بند، وما ليس في الحكم (المعروفة الغياب) له بند أيضاً
    # لأنه يُقال في الجملة ولا يُعدّ خللاً جديداً.
    assert read <= set(FIELD_EVIDENCE), (
        f"حقول يقرأها الحكم ولا بند لها في الجملة: {sorted(read - set(FIELD_EVIDENCE))}"
    )
    assert "known_missing" in FIELD_EVIDENCE


@pytest.mark.parametrize("field", sorted(FIELD_EVIDENCE))
def test_every_counted_problem_appears_in_the_sentence(field: str) -> None:
    empty = integrity_sentence(report_with())
    report = report_with(**{field: ["اسم.jpg"]})
    sentence = integrity_sentence(report)
    if field != "known_missing":
        assert report.clean is False, f"{field} لا يجعل الحكم غير سليم"
    assert sentence != empty, f"{field} لا يُقال"
    evidence = FIELD_EVIDENCE[field]
    if evidence is not None:
        assert evidence in sentence, f"{field}: {sentence}"


def test_a_known_missing_photo_means_the_library_is_not_called_sound() -> None:
    """الخلل الوحيد المعروف: صورة عرف الفهرس غيابها. «بلا خلل» كذب."""
    report = report_with(known_missing=["a/اسم.jpg"])
    report.rows = 2  # اثنتان تُظهر الصيغة: بعد «في» تُجرّ «صورتين»
    assert report.clean is True, "الحكم لا يعدّها خللاً جديداً"
    sentence = integrity_sentence(report)
    assert "بلا خلل" not in sentence, sentence
    assert "اسم.jpg" in sentence
    assert "صورتين" in sentence, "بعد «في» يُجرّ المعدود: صورتين لا صورتان"


def test_a_known_missing_photo_is_not_dropped_by_another_problem() -> None:
    report = report_with(known_missing=["a/اسم.jpg"], no_thumbnail=["b/آخر.jpg"])
    sentence = integrity_sentence(report)
    assert "اسم.jpg" in sentence and "آخر.jpg" in sentence, sentence


def test_the_sentence_is_measured_against_the_disk_not_the_counter(tmp_path: Path) -> None:
    """مكتبة حقيقية: ملف يُحذف من القرص، فتُقاس الجملة على ما بقي هناك."""
    root = tmp_path / "lib"
    for index in (1, 2, 3):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (index * 50, 10, 10)).save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    assert integrity_sentence(library.integrity_report()).endswith("بلا خلل.")

    library.entries["a/p1.jpg"].path.unlink()
    library.scan()
    report = library.integrity_report()
    sentence = integrity_sentence(report)
    assert report.known_missing == ["a/p1.jpg"], report.known_missing
    assert "بلا خلل" not in sentence, sentence
    assert "p1.jpg" in sentence, sentence
