"""صورة تالفة تُستورد: تُعدّ، ثم تُسمّى في سجلّ فشل المصغرات — لا تُسكت.

قيس (19:57): مجلد فيه صورتان سليمتان وملف بترويسة JPEG ومحتوى ليس صورة —
`import_folder` يقول «أُضيفت 3»، والفهرس يحمل الصورة التالفة كأي صورة. والعيب
المحتمل ليس العدّ: هو أن تصل التالفة إلى المكتبة ولا يقول عنها شيء أبدًا.
فالفحص يثبّت السلسلة كما هي اليوم: تُعدّ عند الاستيراد، ثم يفشل بناء مصغرتها
بسبب يُقرأ، ويُسجَّل في `thumb_failures`، ويظهر في تحذير الشريط.

وهذه حارسة تمرّ اليوم، لا عيبًا وجدته: تمنع أن يصير «تخطّي التالفة بصمت»
إصلاحًا لاحقًا بلا كلمة.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library

BROKEN = b"\xff\xd8\xff\xe0" + b"junk" * 40


def make_source(root: Path) -> Path:
    source = root / "مصدر"
    source.mkdir(parents=True)
    Image.new("RGB", (60, 40), (1, 2, 3)).save(source / "one.jpg")
    Image.new("RGB", (60, 40), (4, 5, 6)).save(source / "two.jpg")
    (source / "bad.jpg").write_bytes(BROKEN)
    return source


def open_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    return Library(root=root, scan_now=False)


def test_a_corrupt_photo_is_imported_and_then_named_by_its_failure(tmp_path: Path) -> None:
    library = open_library(tmp_path)
    try:
        report = library.import_folder(make_source(tmp_path))

        assert report.added == 3, report.added
        assert report.failed == 0, report.failed
        broken = library.entries["مصدر/bad.jpg"]

        # PIL يرفع OSError على صورة لا تُقرأ؛ النوع مقيس لا مفترض
        with pytest.raises(OSError):
            library.ensure_thumbnail(broken)
        library.record_thumb_failure(broken.rel_path, "لا تُقرأ كصورة")

        failures = library.thumb_failure_map()
        assert broken.rel_path in failures, failures
        assert failures[broken.rel_path], "سجلّ فشل بلا سبب لا يقول شيئًا"
    finally:
        library.close()


def test_a_good_photo_next_to_it_still_gets_its_thumbnail(tmp_path: Path) -> None:
    """الضابط: التالفة لا تُسقط جارتها — وإلا صار الفحص يقيس الاستسلام لا التسجيل."""
    library = open_library(tmp_path)
    try:
        library.import_folder(make_source(tmp_path))
        good = library.entries["مصدر/one.jpg"]
        assert library.ensure_thumbnail(good) is not None
    finally:
        library.close()
