"""ملف مفتوح في برنامج آخر: الرسالة تقول السبب، ولا صفّ يدّعي ما لم يقع.

هذا أكثر فشل يقع فعلًا على جهاز صاحب المكتبة، وأقلّه قابلية للمحاكاة على لينكس
(لا قفل ملفات فيه). فالحالة تُصنع بالخطأ نفسه: PermissionError بـwinerror 32 كما
يرفعها ويندوز لملف مفتوح، ويُقاس ما يُقال وما يبقى على القرص والفهرس.
"""

from __future__ import annotations

import errno
import shutil
from pathlib import Path

import pytest
from PIL import Image

from core import Library, describe_io_error
from ui.base import failure_text


def locked_error() -> PermissionError:
    """نفس ما يرفعه ويندوز: EACCES وwinerror 32 (مشاركة)."""
    error = PermissionError(errno.EACCES, "الملف مقفول")
    error.winerror = 32
    return error


def library_with_photo(tmp_path: Path) -> tuple[Library, Path]:
    path = tmp_path / "Data" / "a" / "قطة.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(path)
    library = Library(root=tmp_path, scan_now=True)
    return library, path


def test_the_reason_says_the_file_is_open_not_the_folder_permission() -> None:
    assert "مفتوح في برنامج آخر" in describe_io_error(locked_error())
    assert "صلاحية" not in describe_io_error(locked_error())
    # ومجلد بلا صلاحية يبقى يقول ذلك: الحالتان لا تُخلطان.
    plain = PermissionError(errno.EACCES, "denied")
    assert "صلاحية" in describe_io_error(plain)


def test_the_message_names_the_photo_and_the_way_out(tmp_path: Path) -> None:
    said = failure_text("نقل الصورة", locked_error(), "قطة")
    assert "قطة" in said, said
    assert "مفتوح في برنامج آخر" in said, said
    assert "أغلق البرنامج" in said, said


def test_a_locked_move_leaves_the_row_and_the_files_where_they_were(
    tmp_path: Path, monkeypatch
) -> None:
    """الحالات الثلاث: صفّ لا يقول «موجود» على ملف لم ينتقل، ولا ملف بلا صفّ."""
    library, path = library_with_photo(tmp_path)
    real_move = shutil.move

    def refuse(_src, _dst):
        raise locked_error()

    monkeypatch.setattr(shutil, "move", refuse)
    try:
        entry = library.entries["a/قطة.jpg"]
        with pytest.raises(PermissionError):
            library.move_to_category(entry, "ب")
    finally:
        monkeypatch.setattr(shutil, "move", real_move)

    try:
        row = library.row("a/قطة.jpg")
        assert row is not None and row["status"] == "ok", "الصفّ تغيّر رغم أن الملف لم ينتقل"
        assert path.exists(), "الملف غاب من مكانه"
        assert not (tmp_path / "Data" / "ب" / "قطة.jpg").exists(), "نسخة في التصنيف الجديد"
        assert library.conn.execute(
            "SELECT COUNT(*) FROM items WHERE folder = 'ب'"
        ).fetchone()[0] == 0, "صفّ في التصنيف الجديد بلا ملف"
        assert library.count("ok") == 1
    finally:
        library.close()


def test_a_locked_thumbnail_does_not_leave_the_row_on_the_old_path(
    tmp_path: Path, monkeypatch
) -> None:
    """الصورة تنتقل والمصغرة مقفولة: الصفّ يتبع الصورة، والمصغرة تُبنى.

    قيس قبل الإصلاح: الاستثناء يخرج قبل كتابة الصفّ، فيبقى الصفّ على المسار
    القديم والملف في الجديد — صورة لا تظهر في المكتبة، وملف في تصنيف بلا صفّ
    (يُضيفه فحص تالٍ صورةً جديدة بلا اسمه ولا قصّه).
    """
    library, path = library_with_photo(tmp_path)
    while library.fill_missing_thumbs(50):
        pass
    entry = library.entries["a/قطة.jpg"]
    real_move = shutil.move

    def refuse(_src, _dst):
        raise locked_error()

    def move_everything_but_the_thumbnail(src, dst):
        if "Thumbnails" in str(src) or "Thumbnails" in str(dst):
            return refuse(src, dst)
        return real_move(src, dst)

    monkeypatch.setattr(shutil, "move", move_everything_but_the_thumbnail)
    try:
        moved = library.move_to_category(entry, "ب")
    finally:
        monkeypatch.setattr(shutil, "move", real_move)

    try:
        assert moved.rel_path == "ب/قطة.jpg"
        row = library.row("ب/قطة.jpg")
        assert row is not None and row["status"] == "ok", "الصفّ لم يتبع الصورة"
        assert library.row("a/قطة.jpg") is None, "صفّ بقي على المسار القديم"
        assert (tmp_path / "Data" / "ب" / "قطة.jpg").exists()
        assert not path.exists()
        assert row["thumb"] is None, "الصفّ يدّعي مصغرة لم تُنقل"
        assert "ب/قطة.jpg" in library.next_missing_thumbs(10), "المصغرة لن تُعاد"
        assert library.conn.execute(
            "SELECT COUNT(*) FROM items WHERE folder = 'ب'"
        ).fetchone()[0] == 1
    finally:
        library.close()
