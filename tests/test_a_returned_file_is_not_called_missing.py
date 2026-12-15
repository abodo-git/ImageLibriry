"""قاعدة: ملفٌ عاد إلى مكانه لا يُقال عنه إنه غائب.

قيس قبل الإصلاح (16:16): صورة حُذفت من خارج البرنامج (فصار صفّها
``status='missing'``)، ثم أُعيد ملفها من نسخة احتياطية بلا مرور على البرنامج،
فقال التقرير: «صورة واحدة معروفة بأن ملفها غائب من فحص سابق، أوّلها
«d/p2.jpg»» — خبرٌ عن الماضي يُقرأ كخبر عن الحاضر، والملف على القرص.

والسبب أن ``integrity_report`` كان يقرأ العمود وحده: ``status == 'missing'``
← ``known_missing``. الآن يُقاس على القرص في اللقطة نفسها: ملفه هناك ←
``returned``، وإلا فهو ``known_missing`` حقاً.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library
from ui.base import RESCAN_FIX, integrity_rows, integrity_sentence


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    for index in (1, 2):
        Image.new("RGB", (80, 60), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    library = Library(root=root, scan_now=True)
    return library


def gone_then_back(library: Library) -> str:
    victim = library.all_entries()[0]
    saved = victim.path.read_bytes()
    victim.path.unlink()
    library.scan()
    assert library.entries[victim.rel_path].status == "missing"
    victim.path.write_bytes(saved)
    return victim.rel_path


def test_a_returned_file_is_counted_as_returned_not_missing(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = gone_then_back(library)
        report = library.integrity_report()

        assert report.returned == [rel_path], report.returned
        assert report.known_missing == [], report.known_missing
        # والفهرس لا يوافق القرص: العمود يقول غائبة والملف هناك.
        assert report.clean is False
    finally:
        library.close()


def test_the_sentence_says_the_file_is_back(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = gone_then_back(library)
        said = integrity_sentence(library.integrity_report())

        assert "ملفها في مكانه" in said, said
        assert rel_path in said, said
        assert "معروفة بأن ملفها غائب" not in said, said
    finally:
        library.close()


def test_a_row_offers_the_rescan_that_brings_it_back(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = gone_then_back(library)
        rows = integrity_rows(library.integrity_report())

        row = next((item for item in rows if rel_path in item.found), None)
        assert row is not None, [item.found for item in rows]
        assert row.action == "_rescan_from_disk"
        assert row.fix == RESCAN_FIX
    finally:
        library.close()


def test_a_file_that_stayed_gone_is_still_called_gone(tmp_path: Path) -> None:
    """الضابط المقابل: لا يُصلَح الوصف بقلبه، فالغائب فعلاً يبقى غائباً."""
    library = make_library(tmp_path)
    try:
        victim = library.all_entries()[0]
        victim.path.unlink()
        library.scan()
        report = library.integrity_report()

        assert report.returned == [], report.returned
        assert report.known_missing == [victim.rel_path], report.known_missing
        assert "معروفة بأن ملفها غائب" in integrity_sentence(report)
    finally:
        library.close()
