"""القرص الممتلئ أثناء الاستيراد: سبب مكتوب، ولا نسخة نصف مكتوبة في Data."""

from __future__ import annotations

import errno
import re
import sqlite3
from pathlib import Path

from PIL import Image

import core
from core import Library, describe_io_error
from ui import base as base_module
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
    # رفض مكتوب لصاحب المكتبة يمرّ كما هو؛ و``ValueError`` عادي نصّه من
    # النظام فلا يمرّ (انظر test_failure_messages).
    from core import UserFacingValueError

    assert describe_io_error(UserFacingValueError("اسم غير صالح")) == "اسم غير صالح"
    assert describe_io_error(ValueError("boom")) == "خطأ غير متوقع لم يعرفه البرنامج"

def test_index_errors_are_named_in_arabic_never_passed_through() -> None:
    """خطأ الفهرس بلا errno كان نصه الإنجليزي يعبر إلى رسالة عربية."""
    cases = {
        "database or disk is full": "القرص ممتلئ",
        "attempt to write a readonly database": "للقراءة فقط",
        "database is locked": "مشغول",
        "database disk image is malformed": "تالف",
        "unable to open database file": "تعذّر فتح",
        "some other sqlite problem": "خطأ في فهرس",
    }
    for text, expected in cases.items():
        reason = describe_io_error(sqlite3.OperationalError(text))
        assert expected in reason, (text, reason)
        assert re.search(r"[A-Za-z]", reason) is None, f"نص إنجليزي في: {reason}"


def test_a_full_index_failure_tells_the_user_what_to_do() -> None:
    """الرسالة تقول ما جرى (الفهرس) وما يعمله المستخدم (مساحة)."""
    said = base_module.failure_text(
        "حفظ التعديل", sqlite3.OperationalError("database or disk is full"), "صورة"
    )
    assert "القرص ممتلئ" in said
    assert "فهرس المكتبة" in said
    assert "فرّغ مساحة" in said
    assert re.search(r"[A-Za-z]", said) is None, said

def test_a_full_disk_stops_the_import_instead_of_grinding(
    tmp_path: Path, monkeypatch
) -> None:
    """القرص ممتلئ: يقف عند أول فشل، لا يجرّب بقية الصور على القرص نفسه."""
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    source = tmp_path / "خارج" / "مجلد"
    for index in range(5):
        make_image(source / f"{index + 1}.jpg", (index * 30, 20, 30))

    real_copy = core.shutil.copy2
    calls = {"n": 0}

    def flaky(source_file, destination_file, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy(source_file, destination_file, **kwargs)

    monkeypatch.setattr(core.shutil, "copy2", flaky)
    report = library.import_folder(source)

    assert report.disk_full is True
    assert report.added == 1
    assert report.failed == 1
    assert calls["n"] == 2, "جرّب بقية الصور على قرص ممتلئ"
    summary = bulk_module.BulkImportScreen._import_summary(report)
    assert "القرص ممتلئ" in summary
    assert "فرّغ مساحة" in summary
    library.close()
