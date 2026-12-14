"""قاعدة: نقرة تُغلق حوارها لا تصمت - لا في التسمية ولا في الحذف.

الحذف النهائي لا رجعة فيه: فشله لا يُبتلع، ولا يُقال «حُذفت» قبل أن يقع.
وإعادة التسمية كانت تكتب الاسم في الذاكرة قبل الفهرس، فاسم جديد في الشاشة
يختفي عند أول تحديث بلا تفسير.
"""

from __future__ import annotations

import errno
import sqlite3
from pathlib import Path

from PIL import Image
from test_move_rollback import screen_for

from core import Library


def library_with_one_photo(tmp_path: Path) -> Library:
    path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    return library


def test_a_failed_rename_leaves_the_old_name_everywhere(tmp_path: Path) -> None:
    """الفهرس أولاً: فشل الكتابة لا يترك اسماً جديداً في الشاشة وحدها."""
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        before = entry.name

        def refuse(*_args, **_kwargs):
            raise sqlite3.OperationalError("database is locked")

        library._touch = refuse  # type: ignore[method-assign]
        try:
            library.rename(entry, "اسم جديد")
        except sqlite3.OperationalError:
            pass
        else:  # pragma: no cover - الفشل هو ما يُقاس
            raise AssertionError("لم يُرفع خطأ الكتابة")

        assert entry.name == before, "الاسم تغيّر في الذاكرة ولوحده"
        row = library.row("a/2026-09-01_101010.jpg")
        assert row is not None and row["name"] == before
    finally:
        library.close()


def test_a_failed_permanent_delete_says_so_and_claims_nothing(tmp_path: Path) -> None:
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.EACCES, "الملف مقفول")

        library.purge = refuse  # type: ignore[method-assign]
        assert screen._apply_delete(entry, purge=True) is False
        assert said["error"], "لم يُقل للمستخدم شيئاً"
        assert "لا صلاحية" in said["error"][0]
        assert said["toast"] == [], "قيل «حُذفت» ولم تُحذف"
    finally:
        library.close()


def test_a_failed_trash_says_so_and_keeps_the_photo(tmp_path: Path) -> None:
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.ENOSPC, "القرص ممتلئ")

        library.trash = refuse  # type: ignore[method-assign]
        assert screen._apply_delete(entry, purge=False) is False
        assert said["error"] and "القرص ممتلئ" in said["error"][0]
        assert said["toast"] == []
        assert entry.path.exists(), "الصورة تُركت في مكانها فعلاً"
    finally:
        library.close()


def test_a_real_delete_says_it_once(tmp_path: Path) -> None:
    library = library_with_one_photo(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        screen, said = screen_for(library)
        shown: list[str] = []
        screen.show_library = lambda: shown.append("library")
        undo: list[object] = []
        screen._toast_undo = lambda message, on_undo: undo.append((message, on_undo))
        assert screen._apply_delete(entry, purge=False) is True
        assert said["error"] == []
        assert shown == ["library"]
        assert len(undo) == 1
        # الملف خرج من Data، ومفتاح الصفّ صار مساره في السلة.
        assert not (library.data_dir / "a" / "2026-09-01_101010.jpg").exists()
        assert library.row(entry.rel_path)["status"] == "trashed"
    finally:
        library.close()
