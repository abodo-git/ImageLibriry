"""ضمان: الحذف النهائي الذي فشل يترك الحال كما كان، لا نصف حذف.

قيست هذه الحال بمسبار 13:52 ثم صارت ضماناً محروساً: مجلد السلة غير قابل
للكتابة، فـ``purge`` يرفع PermissionError، والصفّ يبقى ``trashed``، والملف يبقى
على القرص. لا صفّ محذوف وملف باقٍ، ولا العكس.

والواجهة تسمّي السبب (``failure_text("الحذف النهائي", ...)``)، فلا يُترك
المستخدم أمام فعل لم يقع بلا كلمة.

والاختبار لا يعمل على ويندوز: صلاحيات ``chmod`` هناك لا تمنع الحذف، فالحال
لا تُصنع. والفحص يُتخطّى صراحةً بدل أن يمرّ كأنه قاس شيئاً.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from PIL import Image

from core import Library

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="chmod لا يمنع الحذف على ويندوز: الحال لا تُصنع"
)


def make_library(root: Path) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(2):
        Image.new("RGB", (60, 40), (10, 20, 30)).save(folder / f"IMG_000{index}.jpg")
    library = Library(root=root)
    library.scan()
    return library


def test_a_purge_that_cannot_delete_changes_nothing(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    rel = "d/IMG_0000.jpg"
    entry = library.entries[rel]
    library.trash(entry)
    target = library.root / library.row(entry.rel_path)["trash_path"]
    folder = target.parent
    os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(OSError):
            library.purge(entry)

        row = library.row(entry.rel_path)
        assert row is not None, "الصفّ اختفى رغم أن الملف لم يُحذف"
        assert row["status"] == "trashed", row["status"]
        assert target.exists(), "الملف اختفى والصفّ بقي: نصف حذف"
    finally:
        os.chmod(folder, 0o755)
        library.close()


def test_a_purge_that_works_removes_both(tmp_path: Path) -> None:
    """والاتجاه الآخر: الحذف الناجح يزيل الصفّ والملف معاً."""
    library = make_library(tmp_path / "lib")
    rel = "d/IMG_0000.jpg"
    entry = library.entries[rel]
    library.trash(entry)
    target = library.root / library.row(entry.rel_path)["trash_path"]
    try:
        library.purge(entry)
        assert library.row(entry.rel_path) is None, "الصفّ بقي بعد حذف ناجح"
        assert not target.exists(), "الملف بقي بعد حذف ناجح"
    finally:
        library.close()
