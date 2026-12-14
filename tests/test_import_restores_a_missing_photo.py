"""الاستيراد يعيد صورةً ملفها غائب، ولا يقول عنها «موجودة بالفعل».

الفهرس يَعِد بأن الصفّ يبقى ببياناته الوصفية (الاسم والتاريخ والقص) حتى يعود
الملف، والاستيراد هو الطريق الطبيعي لعودته. وكانت المقارنة بالبصمة تعدّ صفّاً
ملفه غائب صورةً موجودة، فتقول النتيجة «تُخطّي، موجودة بالفعل» ولا تنسخ شيئاً:
قيس في مسبار 14:02 - أضيف 0 وتُخطّي 2، والملف ما زال غائباً من Data.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


def _photo(path: Path, colour: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (600, 400), colour).save(path)


@pytest.fixture()
def library(tmp_path: Path):
    source = tmp_path / "src"
    _photo(source / "a.jpg", (10, 120, 200))
    _photo(source / "b.jpg", (200, 40, 30))
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=True)
    yield lib, source
    lib.close()


def _entry(lib: Library, name: str):
    return next(entry for entry in lib.entries.values() if entry.name == name)


def test_a_missing_photo_is_restored_by_importing_its_folder(library) -> None:
    """حُذف ملف من Data: إعادة استيراد مجلده تعيده، ولا تقول إنه موجود."""
    lib, source = library
    lib.import_folder(source)
    entry = _entry(lib, "a")
    rel_path = entry.rel_path
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    crop_before = lib.row(rel_path)["crop"]
    assert crop_before is not None

    # الملف يختفي من وراء التطبيق، والفحص يعلّم الصفّ مفقوداً.
    entry.path.unlink()
    lib.scan()
    assert lib.row(rel_path)["status"] == "missing"

    report = lib.import_folder(source)

    assert report.added == 1
    assert report.failed == 0
    assert (lib.data_dir / rel_path).exists()
    row = lib.row(rel_path)
    assert row["status"] == "ok"
    # البيانات الوصفية التي وعد الفهرس بحفظها ما زالت مكانها.
    assert row["crop"] == crop_before
    # والمصغرة تُبنى من الصفّ بعد العودة، فلا تبقى الصورة بلا صورة مصغّرة.
    # والحدّ صريح: دفعة تعيد الصورة نفسها إلى الطابور لا تُدار عليها حلقة،
    # فالسقوط رسالة لا تعليق.
    rounds = 0
    while lib.fill_missing_thumbs(10):
        rounds += 1
        assert rounds <= 3, "المصغرة لا تُبنى، والصورة تعود إلى الطابور في كل دفعة"
    assert lib.row(rel_path)["thumb"] is not None
    assert rel_path not in lib.next_missing_thumbs(50)
    assert (lib.root / lib.row(rel_path)["thumb"]).exists()


def test_a_present_photo_is_still_skipped(library) -> None:
    """ضبط موجب: الموجود فعلاً ما زال يُتخطّى، فلا تُنسخ المكتبة مرتين."""
    lib, source = library
    lib.import_folder(source)
    report = lib.import_folder(source)

    assert report.added == 0
    assert report.skipped == 2
    assert len(list((lib.data_dir / "src").iterdir())) == 2


def test_a_trashed_photo_is_still_treated_as_present(library) -> None:
    """المحذوف إلى السلة ملفه في السلة فعلاً: لا يُستورد نسخة ثانية منه."""
    lib, source = library
    lib.import_folder(source)
    entry = _entry(lib, "a")
    lib.trash(entry)

    report = lib.import_folder(source)

    assert report.added == 0
    assert report.skipped == 2


def test_a_row_that_lost_its_pointer_gets_it_back(library) -> None:
    """الصفّ بلا مؤشر والملف موجود: يُكتب المؤشر، ولا يُتبنّى الملف بلا كتابة.

    هذا هو النصف الثاني من عودة الصورة: إعادة الإدخال تكتب عمود ``thumb``
    فارغاً، وملف المصغرة يبقى على القرص. ``ensure_thumbnail`` كان يثق بحقل
    الكائن فيُرجع الملف بلا أن يكتب المؤشر، فيبقى الصفّ بلا مصغرة أبداً،
    و``next_missing_thumbs`` يعرض الصورة في كل دفعة، فحلقة «أعد صناعة
    المصغرات» لا تنتهي.
    """
    lib, source = library
    lib.import_folder(source)
    entry = _entry(lib, "a")
    rel_path = entry.rel_path
    while lib.fill_missing_thumbs(10):
        pass
    assert lib.row(rel_path)["thumb"] is not None
    thumb_file = lib.root / lib.row(rel_path)["thumb"]
    assert thumb_file.exists()

    # الحالة بعد إعادة إدخال صورة عاد ملفها: الملف موجود والصفّ بلا مؤشر.
    lib.conn.execute("UPDATE items SET thumb = NULL WHERE rel_path = ?", (rel_path,))
    lib.conn.commit()
    assert lib.row(rel_path)["thumb"] is None
    assert entry.thumb_path is not None and entry.thumb_path.exists()

    rounds = 0
    while lib.fill_missing_thumbs(10):
        rounds += 1
        assert rounds <= 3, "الصفّ يعود إلى الطابور في كل دفعة"

    assert lib.row(rel_path)["thumb"] is not None
    assert rel_path not in lib.next_missing_thumbs(50)
