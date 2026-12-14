"""قاعدة: مسار الاستيراد المتعدد يضع كل ملف مختار على القرص، لا صفًّا لكل ملف.

كان اختباره الوحيد يقيس ``count("ok")``: عدد الصفوف. وصفّ قد يوجد وملفّه غائب،
فيمرّ الاختبار والصور لم تُنسخ. هذا يقيس القرص: ثلاثة ملفات بأسمائها، بايتات كل
واحد كبايتات مصدره، والأصل باقٍ في مكانه.
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image

from core import Library


def make_library(root: Path) -> Library:
    (root / "Data").mkdir(parents=True)
    return Library(root=root)


def a_photo(folder: Path, name: str, stamp: float, color=(10, 20, 30)) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (200, 150), color).save(path)
    os.utime(path, (stamp, stamp))
    return path


def files_in_data(root: Path) -> list[Path]:
    return sorted(
        path for path in (root / "Data").rglob("*") if path.is_file()
    )


def test_three_selected_files_are_three_files_in_data(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        sources = [
            a_photo(tmp_path / "outside", f"IMG_000{index}.jpg", 1600000000 + index,
                    (index * 40, 20, 30))
            for index in (1, 2, 3)
        ]
        report = library.import_files(sources)
        assert report.added == 3, report

        on_disk = files_in_data(tmp_path / "lib")
        assert len(on_disk) == 3, [path.name for path in on_disk]
        # كل مصدر له ملف في Data ببايتاته، لا صفّ يشير إلى الهواء.
        copied = [path.read_bytes() for path in on_disk]
        for source in sources:
            assert source.read_bytes() in copied, source.name
            assert source.exists(), f"{source.name} نُقل بدل أن يُنسخ"

        names_on_disk = {path.name for path in on_disk}
        assert {Path(entry.rel_path).name for entry in library.all_entries()} == names_on_disk
    finally:
        library.close()


def test_importing_the_same_three_again_adds_nothing_to_the_disk(tmp_path: Path) -> None:
    """الوثيقة تقول: يتخطّى الموجود بالبصمة. يقاس على عدد الملفات لا على التقرير."""
    library = make_library(tmp_path / "lib")
    try:
        sources = [
            a_photo(tmp_path / "outside", f"IMG_000{index}.jpg", 1600000000 + index,
                    (index * 40, 20, 30))
            for index in (1, 2, 3)
        ]
        library.import_files(sources)
        before = files_in_data(tmp_path / "lib")
        assert len(before) == 3

        report = library.import_files(sources)
        after = files_in_data(tmp_path / "lib")
        assert report.added == 0, report
        assert [path.name for path in after] == [path.name for path in before], (
            "أُضيفت نسخة ثانية من الصور نفسها"
        )
    finally:
        library.close()
