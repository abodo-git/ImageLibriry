"""قاعدة: الصفحة الرئيسية تسمّي صفحات التوثيق كلها، ولا تسمّي ملفاً غير موجود.

قيس (21:14): `README.md` كان يقول إن `main.py` فيه «كل الشاشات»، والشاشات في
`ui/` (18 ملفاً) — والملف 375 سطراً. وكان يذكر صفحتين من عشر في `docs/`. فمن
يقرأ الصفحة الأولى يبحث عن شاشات ليست هناك، ولا يجد خريطة لبقية التوثيق.

والحارس يقرأ جدول صفحات التوثيق في `README.md` ويطلب أن تكون كل صفحة في `docs/`
مذكورة فيه، وأن يكون كل مسار مذكور في الصفحة موجوداً — إلا ما يُنشئه البرنامج
وقت التشغيل، بإعفاء مكتوب.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"

# ملفات يُنشئها البرنامج ولا تعيش في المستودع.
RUNTIME = {
    "library.db": "فهرس SQLite يُنشأ في مجلد المكتبة عند أول تشغيل",
    "library.json": "ملف قديم يُستورد ثم يُعاد تسميته",
}


def listed_pages() -> list[str]:
    text = README.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"`(docs/[A-Za-z0-9_-]+\.md)`", text)))


def doc_pages() -> list[str]:
    return sorted(f"docs/{path.name}" for path in (ROOT / "docs").glob("*.md"))


def test_every_docs_page_is_in_the_map() -> None:
    missing = [page for page in doc_pages() if page not in listed_pages()]
    assert not missing, "صفحات في docs/ ليست في خريطة الصفحة الرئيسية: " + "، ".join(missing)


def test_the_map_names_pages_that_exist() -> None:
    missing = [page for page in listed_pages() if not (ROOT / page).is_file()]
    assert not missing, "خريطة الصفحة الرئيسية تسمّي صفحات غير موجودة: " + "، ".join(missing)


def test_every_named_path_exists() -> None:
    text = README.read_text(encoding="utf-8")
    named = sorted(set(re.findall(r"`([A-Za-z0-9_./-]+\.(?:py|md|bat))`", text)))
    missing = [name for name in named if not (ROOT / name).exists() and name not in RUNTIME]
    assert not missing, "الصفحة الرئيسية تسمّي ملفات غير موجودة: " + "، ".join(missing)


def test_the_guard_has_pages_to_check() -> None:
    """النطاق نفسه مقيس: خريطة فارغة تمرّ بلا أن تقيس شيئاً."""
    assert len(doc_pages()) >= 10, doc_pages()
    assert len(listed_pages()) >= 10, listed_pages()
