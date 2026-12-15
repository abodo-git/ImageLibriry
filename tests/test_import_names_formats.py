"""قاعدة: صيغة صورة لا يقرأها البرنامج تُسمّى، ولا تُسقط بصمت.

مجلد صور iPhone بصيغة HEIC كان يعطي "لم تُضف صور" بلا سبب، فيظن صاحبه أن
مجلده فارغ أو أن البرنامج لم يره. الآن تُعدّ الصيغ وتُكتب في الملخّص، وإن
كان قارئ HEIC مثبّتاً تُقرأ الصور نفسها.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

import core
from core import Library


def make_image(path: Path, color=(30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (100, 80), color).save(path)
    return path


def new_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    root.mkdir()
    return Library(root=root, scan_now=True)


def test_a_format_the_program_cannot_read_is_named(tmp_path: Path) -> None:
    """صيغة RAW لا يقرأها البرنامج: تُعدّ وتُسمّى، والصورة المقروءة تُستورد."""
    source = tmp_path / "camera"
    source.mkdir()
    make_image(source / "ok.jpg")
    for index in range(3):
        (source / f"IMG_{index}.cr2").write_bytes(b"raw-bytes")
    library = new_library(tmp_path)
    try:
        report = library.import_folder(source)
        assert report.added == 1
        assert report.unsupported == {".cr2": 3}, report.unsupported
    finally:
        library.close()


def test_the_summary_names_the_format(tmp_path: Path) -> None:
    """الملخّص يقول الصيغة بامتدادها وعددها، لا "لم تُضف صور" وحدها."""
    from ui.bulk import BulkImportScreen

    source = tmp_path / "camera"
    source.mkdir()
    for index in range(2):
        (source / f"IMG_{index}.cr2").write_bytes(b"raw-bytes")
    library = new_library(tmp_path)
    try:
        summary = BulkImportScreen._import_summary(library.import_folder(source))
        # الرقم مع اسم الصيغة في جملة واحدة: «تُخطّيت صورتان» بلا امتداد
        # لا تقول له ما يحوّله، وامتدادٌ بلا عدد لا يقول كم.
        assert "تُخطّيت صورتان بصيغة .cr2 لا يقرأها البرنامج" in summary, summary
        assert "لم تُضف صور" in summary, summary
    finally:
        library.close()


def test_each_format_is_named_with_its_own_count(tmp_path: Path) -> None:
    """صيغتان في مجلد واحد: لكل واحدة جملتها وعددها، ولا عدد بلا امتداد."""
    from ui.bulk import BulkImportScreen

    source = tmp_path / "mixed"
    source.mkdir()
    make_image(source / "ok.jpg")
    for index in range(3):
        (source / f"IMG_{index}.cr3").write_bytes(b"raw-bytes")
    (source / "one.nef").write_bytes(b"raw-bytes")
    library = new_library(tmp_path)
    try:
        report = library.import_folder(source)
        assert report.unsupported == {".cr3": 3, ".nef": 1}, report.unsupported
        said = BulkImportScreen._import_summary(report)
        assert "تُخطّيت 3 صور بصيغة .cr3 لا يقرأها البرنامج" in said, said
        assert "تُخطّيت صورة واحدة بصيغة .nef لا يقرأها البرنامج" in said, said
        assert "أُضيفت صورة واحدة" in said, said
    finally:
        library.close()


def test_without_the_heic_reader_the_format_is_named_not_ignored(
    tmp_path: Path, monkeypatch
) -> None:
    """الشكل الذي يُشحن بلا قارئ HEIC: الصيغة تُسمّى بدل أن يبدو المجلد فارغاً."""
    source = tmp_path / "iphone"
    source.mkdir()
    for index in range(4):
        (source / f"IMG_{index}.HEIC").write_bytes(b"heic-bytes")
    monkeypatch.setattr(
        core, "IMAGE_EXTENSIONS", core.IMAGE_EXTENSIONS - core.HEIF_EXTENSIONS
    )
    library = new_library(tmp_path)
    try:
        report = library.import_folder(source)
        assert report.added == 0
        assert report.unsupported == {".heic": 4}, report.unsupported
    finally:
        library.close()


def test_heic_is_read_when_the_reader_is_installed(tmp_path: Path) -> None:
    """مع القارئ المثبّت: صور HEIC الحقيقية تُستورد وتُقرأ، لا تُعدّ فقط."""
    pytest.importorskip("pillow_heif")
    if not core.HEIF_SUPPORTED:  # pragma: no cover - يعتمد على البيئة
        pytest.skip("pillow-heif مثبّت لكن التسجيل فشل")
    source = tmp_path / "iphone"
    source.mkdir()
    for index in range(2):
        Image.new("RGB", (160, 120), (index * 60, 40, 90)).save(
            source / f"IMG_{index}.HEIC", format="HEIF"
        )
    library = new_library(tmp_path)
    try:
        report = library.import_folder(source)
        assert report.added == 2, report
        assert report.unsupported == {}
        entry = library.all_entries()[0]
        with Image.open(library.data_dir / entry.rel_path) as picture:
            assert picture.size == (160, 120)
    finally:
        library.close()
