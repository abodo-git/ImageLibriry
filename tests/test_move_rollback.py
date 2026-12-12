"""قاعدة: نقل التصنيف لا يُبقي صورةً في مسار وفهرساً في آخر.

الفشل الذي يُقاس هنا ليس فشل الكتابة العادي (الفهرس يفشل، فتُردّ الصورة إلى
مكانها). المُقاس هو الفشل المزدوج: الفهرس يرفض، والردّ نفسه يُرفض لأن الملف
مقفول أو القرص لا يقبل الكتابة. في ذلك الحال كانت الصورة تبقى في المسار
الجديد بلا أن يعرف الفهرس، فلا تراها المكتبة، وفحصٌ تالٍ يضيفها صورةً جديدة
بلا اسمها ولا قصّها ولا دورانه.
"""

from __future__ import annotations

import errno
import shutil
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

import core
from core import Library, PhotoLeftAtNewPath


def library_with_one_photo(tmp_path: Path) -> Library:
    path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 90), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def block_moves_to(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """يمنع أي نقل يريد أن يهبط في ``path`` - أي ردّ الصورة إلى مكانها."""
    real_move = shutil.move

    def blocked(source, destination, *args, **kwargs):
        if Path(destination) == path:
            raise OSError(errno.EACCES, "الملف مقفول")
        return real_move(source, destination, *args, **kwargs)

    monkeypatch.setattr(core.shutil, "move", blocked)


def test_a_failed_index_write_puts_the_photo_back(tmp_path: Path) -> None:
    """الحال العادي: الفهرس يرفض، والردّ ينجح، فلا يتغيّر شيء."""
    library = library_with_one_photo(tmp_path)
    old_path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]

        def refuse(*_args, **_kwargs):
            raise sqlite3.OperationalError("database is locked")

        library._write_moved_row = refuse  # type: ignore[method-assign]
        with pytest.raises(sqlite3.OperationalError):
            library.move_to_category(entry, "b")

        assert old_path.exists(), "لم تُردّ الصورة إلى مكانها"
        assert not (tmp_path / "Data" / "b" / "2026-09-01_101010.jpg").exists()
        assert library.row("a/2026-09-01_101010.jpg") is not None
        assert entry.rel_path == "a/2026-09-01_101010.jpg"
    finally:
        library.close()


def test_the_index_follows_the_disk_when_the_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """الردّ مرفوض: المحاولة الثانية تكتب المسار الذي فيه الملف فعلاً."""
    library = library_with_one_photo(tmp_path)
    old_path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    new_path = tmp_path / "Data" / "b" / "2026-09-01_101010.jpg"
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        block_moves_to(old_path, monkeypatch)
        real_write = Library._write_moved_row
        calls = {"count": 0}

        def first_refused(self, *args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise sqlite3.OperationalError("database is locked")
            return real_write(self, *args, **kwargs)

        monkeypatch.setattr(Library, "_write_moved_row", first_refused)
        moved = library.move_to_category(entry, "b")

        assert calls["count"] == 2
        assert new_path.exists() and not old_path.exists()
        assert library.row("a/2026-09-01_101010.jpg") is None
        assert library.row("b/2026-09-01_101010.jpg") is not None
        assert moved.rel_path == "b/2026-09-01_101010.jpg"
        assert entry.path == new_path
        # الصورة تبقى مرئية: اسمها وقصّها يتبعانها إلى المسار الجديد
        assert "b/2026-09-01_101010.jpg" in dict(library.entries)
    finally:
        library.close()


def test_a_double_failure_says_where_the_photo_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """الردّ مرفوض والفهرس يرفض مرتين: الرسالة تقول المسارين، لا رقم نظام."""
    library = library_with_one_photo(tmp_path)
    old_path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    new_path = tmp_path / "Data" / "b" / "2026-09-01_101010.jpg"
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        block_moves_to(old_path, monkeypatch)

        def refuse(*_args, **_kwargs):
            raise sqlite3.IntegrityError("UNIQUE constraint failed: items.rel_path")

        monkeypatch.setattr(Library, "_write_moved_row", refuse)
        with pytest.raises(PhotoLeftAtNewPath) as raised:
            library.move_to_category(entry, "b")

        said = str(raised.value)
        assert "b/2026-09-01_101010.jpg" in said
        assert "a/2026-09-01_101010.jpg" in said
        assert new_path.exists(), "الصورة ليست في المسار الذي تقوله الرسالة"
        # والرسالة تمرّ من مسار أخطاء الواجهة كما هي: جملة عربية بلا errno
        assert core.describe_io_error(raised.value) == said
    finally:
        library.close()


# ---------------------------------------------------------------------------
# مسار الواجهة: نقرة «نقل» لا تُغلق الحوار على صمت
# ---------------------------------------------------------------------------


def screen_for(library: Library):
    """شاشة التفاصيل بلا صفحة: ما يُقاس هنا قرار النقل ورسالته فقط."""
    from ui.detail import DetailScreen

    screen = object.__new__(DetailScreen)
    screen.library = library
    said: dict[str, list[str]] = {"toast": [], "error": [], "detail": []}
    screen._toast = lambda message, error=False: said["toast"].append(message)
    screen._error = lambda message: said["error"].append(message)
    screen.show_detail = lambda entry: said["detail"].append(entry.rel_path)
    return screen, said


def test_a_failed_move_in_the_dialog_says_why(tmp_path: Path) -> None:
    """كانت النقرة تُغلق الحوار ثم يرفع النقل استثناءً لا يقرأه أحد."""
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.EACCES, "الملف مقفول")

        library.move_to_category = refuse  # type: ignore[method-assign]
        assert screen._apply_move(entry, "b") is False
        assert said["error"], "لم يُقل للمستخدم شيئاً"
        assert "لا صلاحية" in said["error"][0]
        # اسم الملف لا الاسم المعروض: سطر الفشل يقول ما يُبحث عنه على القرص
        assert Path(entry.rel_path).name in said["error"][0]
        assert said["toast"] == [], "قيل «نُقلت» ولم تُنقل"
    finally:
        library.close()


def test_moving_into_the_same_category_is_not_a_move(tmp_path: Path) -> None:
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)
        assert screen._apply_move(entry, "a") is False
        assert said["toast"] == ["الصورة في هذا التصنيف أصلاً"]
        assert entry.rel_path == "a/2026-09-01_101010.jpg"
    finally:
        library.close()


def test_a_move_in_the_dialog_names_where_the_photo_went(tmp_path: Path) -> None:
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)
        assert screen._apply_move(entry, "b") is True
        assert said["toast"] == ["نُقلت الصورة إلى «b»"]
        assert said["detail"] == ["b/2026-09-01_101010.jpg"]
        assert (tmp_path / "Data" / "b" / "2026-09-01_101010.jpg").exists()
    finally:
        library.close()
