"""قاعدة: صفحة تشير إلى اختبار غير موجود لا تُثبت شيئاً.

قيس (14:01): `docs/ui-actions.md` يسمّي `tests/test_export_to_path.py` له صفّ
«نسخة معدّلة / اختر مجلداً»، والملف غير موجود — فالصفّ كان يستشهد بورقة لا
تُقرأ. والاختبار الذي يقيس ذلك الصفّ موجود فعلاً: `test_core.py` يقيس حفظ
EXIF وتصحيح وسم الاتجاه، و`test_export_by_path.py` يقيس الكتابة إلى المسار
المكتوب.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = re.compile(r"tests/[A-Za-z0-9_]+\.py")


def missing_references(docs: dict[Path, str]) -> list[str]:
    missing: list[str] = []
    for path, text in docs.items():
        for name in sorted(set(REFERENCE.findall(text))):
            if not (ROOT / name).is_file():
                missing.append(f"{path.name}: {name}")
    return missing


def test_the_guard_catches_a_reference_to_a_missing_test() -> None:
    """الضابط: اسم ملف غير موجود يسقط، وموجود يمرّ."""
    planted = {Path("docs/x.md"): "انظر `tests/test_no_such_file.py`."}
    assert missing_references(planted) == ["x.md: tests/test_no_such_file.py"]
    real = {Path("docs/x.md"): "انظر `tests/test_core.py`."}
    assert missing_references(real) == []


def test_the_guard_reads_the_docs() -> None:
    docs = {path: path.read_text(encoding="utf-8") for path in sorted((ROOT / "docs").glob("*.md"))}
    assert len(docs) >= 8, len(docs)
    references = sum(len(set(REFERENCE.findall(text))) for text in docs.values())
    assert references >= 50, references


def test_every_doc_reference_to_a_test_exists() -> None:
    docs = {path: path.read_text(encoding="utf-8") for path in sorted((ROOT / "docs").glob("*.md"))}
    assert not missing_references(docs), "صفحات تشير إلى اختبارات غير موجودة: " + "، ".join(
        missing_references(docs)
    )
