"""الصفّ يقول من أين جاء التاريخ، والكائن في الذاكرة يقول لا يُعرف.

قيس (00:40): صورتان في مكتبة، إحداهما أضافها صاحبها بتاريخ كتبه بيده
(`date_source = 'user'`) والأخرى وجدها الفحص (`'mtime'`). الصفّ في الفهرس
يحمل المصدر، والكائن المحفوظ في `library.entries` يحمل `None` — لأن
`_insert_entry` و`add_image` يبنيان `Entry` بلا هذا الحقل.

والأثر ما يراه صاحب المكتبة في شاشة التفاصيل: تقول «لا يُعرف من أين جاء هذا
التاريخ، فتحقّق منه قبل أن تعتمد عليه»، وتُخفي سطر «هذا التاريخ من وقت تعديل
الملف». أي أن التطبيق يخبره بشيء غير صحيح عن تاريخ كتبه بيده هو — وهو بالضبط
ما كُتب ملفّ قرّاء `date_source` لمنعه.

والفحص يقيس الأمرين: الكائن والصفّ يتفقان بعد الإضافة وبعد الفحص، وكل بناء
`Entry` في `core.py` يمرّر `date_source` — فبناء ثالث لا ينساه.
"""

from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path

from PIL import Image

from core import DATE_SOURCE_USER, Library

ROOT = Path(__file__).resolve().parent.parent


def test_the_added_photo_carries_the_source_it_was_given(tmp_path: Path) -> None:
    (tmp_path / "Data").mkdir(parents=True)
    source = tmp_path / "a.jpg"
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path, scan_now=False)
    try:
        entry = library.add_image(
            source, "اسم", datetime(2020, 1, 2, 3, 4, 5), date_source=DATE_SOURCE_USER
        )
        assert entry.date_source == DATE_SOURCE_USER
        assert entry.date_source == library.row(entry.rel_path)["date_source"]
    finally:
        library.close()


def test_a_photo_found_by_the_scan_carries_its_source(tmp_path: Path) -> None:
    folder = tmp_path / "Data"
    folder.mkdir(parents=True)
    Image.new("RGB", (60, 40), (90, 20, 30)).save(folder / "b.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.entries["b.jpg"]
        assert entry.date_source == library.row("b.jpg")["date_source"]
        assert entry.date_source, "الكائن يقول لا يُعرف والمصدر مكتوب في الصفّ"
    finally:
        library.close()


def test_every_entry_built_in_core_passes_the_date_source() -> None:
    tree = ast.parse((ROOT / "core.py").read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name != "Entry":
            continue
        keywords = {keyword.arg for keyword in node.keywords}
        if "date_source" not in keywords:
            offenders.append(f"core.py:{node.lineno}")
    assert not offenders, "كائنات تُبنى بلا مصدر تاريخ: " + "، ".join(offenders)
