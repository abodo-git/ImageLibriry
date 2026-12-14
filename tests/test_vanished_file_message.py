"""«اختفى الملف أو المجلد»: جملة واحدة في أربعة مسارات، فتُقال بلا لحظة.

الجملة تُقرأ في التصدير (وصورة قد اختفت قبل أن يبدأ)، وفي التصدير إلى مجلد
اختفى، وفي النقل إلى تصنيف، وفي النقل إلى السلة. ولا نسخ في واحد منها. وكانت
تقول «اختفى الملف أو المجلد في أثناء النسخ»، أي تدّعي لحظةً لم تقع وتصف عملية
لم تبدأ — والمسارات الأربعة كلها قيست (20:05).

والفعل الذي تعذّر يقوله اسمه في السطر («تعذر التصدير…»، «تعذر النقل إلى
السلة…»)، فلا تحتاج الجملة إلى تخمينه.
"""

from __future__ import annotations

import errno
from pathlib import Path

import pytest
from PIL import Image

from core import Library
from ui.base import failure_text


def photo(path: Path, colour: tuple[int, int, int] = (200, 40, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), colour).save(path, quality=95)
    return path


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    photo(root / "Data" / "a" / "p.jpg")
    (root / "Data" / "b").mkdir(parents=True)
    lib = Library(root=root)
    lib.scan()
    yield lib
    lib.close()


def test_exporting_a_photo_that_vanished_claims_no_copy(library: Library) -> None:
    entry = library.entries["a/p.jpg"]
    entry.path.unlink()
    with pytest.raises(FileNotFoundError):
        library.export_entry(entry)
    try:
        library.export_entry(entry)
    except FileNotFoundError as exc:
        said = failure_text("التصدير", exc, "p.jpg")
    assert "اختفى الملف أو المجلد" in said
    assert "أثناء النسخ" not in said, said
    assert "التصدير" in said


def test_exporting_into_a_folder_that_vanished_claims_no_copy(
    library: Library, tmp_path: Path
) -> None:
    entry = library.entries["a/p.jpg"]
    gone = tmp_path / "out"
    gone.mkdir()
    gone.rmdir()
    try:
        library.export_entry(entry, gone)
    except FileNotFoundError as exc:
        said = failure_text(
            "التصدير",
            exc,
            "p.jpg",
            place="المجلد الذي اخترته",
            pick_another="من نافذة التصدير",
        )
    assert "اختفى الملف أو المجلد" in said
    assert "أثناء النسخ" not in said, said


def test_moving_a_photo_that_vanished_says_move_not_copy(library: Library) -> None:
    entry = library.entries["a/p.jpg"]
    entry.path.unlink()
    try:
        library.move_to_category(entry, "b")
    except OSError as exc:
        said = failure_text("النقل إلى تصنيف", exc, "p.jpg")
    assert "اختفى الملف أو المجلد" in said
    assert "أثناء النسخ" not in said, said


def test_trashing_a_photo_that_vanished_says_move_not_copy(library: Library) -> None:
    entry = library.entries["a/p.jpg"]
    entry.path.unlink()
    try:
        library.trash(entry)
    except OSError as exc:
        said = failure_text("النقل إلى السلة", exc, "p.jpg")
    assert "اختفى الملف أو المجلد" in said
    assert "أثناء النسخ" not in said, said


def test_the_reasons_that_were_right_are_unchanged() -> None:
    """ضبط مقابل: القرص الممتلئ والصلاحية لم يكونا موضع العيب."""
    assert (
        failure_text("التصدير", OSError(errno.ENOSPC, "No space left on device"))
        == "تعذر التصدير: القرص ممتلئ، فلا مساحة لنسخ الصور."
        " فرّغ مساحة ثم أعد المحاولة."
    )
    assert failure_text("التصدير", OSError(errno.EACCES, "Permission denied")).startswith(
        "تعذر التصدير: لا صلاحية للكتابة في مجلد المكتبة."
    )
