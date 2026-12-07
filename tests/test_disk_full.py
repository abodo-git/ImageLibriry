"""القرص الممتلئ أثناء الاستيراد: سبب مكتوب، ولا نسخة نصف مكتوبة في Data."""

from __future__ import annotations

import errno
from pathlib import Path

from PIL import Image

import core
from core import Library, describe_io_error
from ui import bulk as bulk_module


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def test_a_full_disk_says_so_and_leaves_no_half_written_copy(
    tmp_path: Path, monkeypatch
) -> None:
    """نصف الاستيراد يفشل: السبب يُقال، والصورة التي نجحت تبقى، ولا أثر للناقصة."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    make_image(source / "أ.jpg")
    make_image(source / "ب.jpg", color=(200, 30, 30))

    real_copy = core.shutil.copy2
    calls = {"n": 0}

    def flaky(source_file, destination_file, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy(source_file, destination_file, **kwargs)

    monkeypatch.setattr(core.shutil, "copy2", flaky)
    report = library.import_folder(source)

    assert report.added == 1
    assert report.failed == 1
    assert report.failure == "القرص ممتلئ، فلا مساحة لنسخ الصور"
    summary = bulk_module.BulkImportScreen._import_summary(report)
    assert "القرص ممتلئ" in summary
    assert len(list(library.data_dir.rglob("*.jpg"))) == 1
    assert library.count("ok") == 1
    library.close()


def test_io_errors_are_named_not_printed_as_numbers() -> None:
    assert (
        describe_io_error(OSError(errno.ENOSPC, "x"))
        == "القرص ممتلئ، فلا مساحة لنسخ الصور"
    )
    assert "صلاحية" in describe_io_error(OSError(errno.EACCES, "x"))
    assert "للقراءة فقط" in describe_io_error(OSError(errno.EROFS, "x"))
    assert describe_io_error(ValueError("اسم غير صالح")) == "اسم غير صالح"
