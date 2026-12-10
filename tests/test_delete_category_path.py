"""قاعدة: حذف التصنيف لا يصمت ولا يصف حالة لم تعد موجودة.

`delete_category` ينقل صور التصنيف إلى السلة واحدة بعد الأخرى. خطأ في الفهرس
وسط الدفعة كان يخرج من `trash_entries` (كانت تمسك OSError وValueError فقط)،
فيصل إلى سطر لا يقرأه أحد: تبقى بعض الصور في السلة والبقية في مكانها،
والتصنيف في الشريط الجانبي، ولا كلمة تقول ما جرى.
"""

from __future__ import annotations

import errno
import sqlite3
from pathlib import Path

from PIL import Image

from core import Library


def library_with_category(tmp_path: Path, count: int = 2) -> Library:
    for index in range(count):
        path = tmp_path / "Data" / "رحلات" / f"2026-09-0{index + 1}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (30, 90, 160 + index)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    return library


def test_an_index_error_midway_counts_as_one_failure_not_an_abort(
    tmp_path: Path,
) -> None:
    """صورة تُنقل وأخرى يفشل فهرسها: تُعدّ فشلاً واحداً وتكمل البقية."""
    library = library_with_category(tmp_path, count=3)
    try:
        real_trash = Library.trash
        calls = {"count": 0}

        def fail_on_second(self, entry):
            calls["count"] += 1
            if calls["count"] == 2:
                raise sqlite3.OperationalError("database or disk is full")
            return real_trash(self, entry)

        library.trash = fail_on_second.__get__(library, Library)  # type: ignore[method-assign]
        report = library.delete_category("رحلات")

        assert report.trashed == 2, "الدفعة توقفت عند أول فشل"
        assert report.failed == 1
        assert "القرص ممتلئ" in report.failure
        assert calls["count"] == 3, "لم تُحاول الصورة الثالثة"
        # ما نُقل فعلاً في السلة، وما فشل ما زال في مكانه
        assert library.count("trashed") == 2
        assert library.count("ok") == 1
    finally:
        library.close()


def test_the_delete_door_says_what_happened_when_it_fails(tmp_path: Path) -> None:
    library = library_with_category(tmp_path, count=1)
    try:
        from ui.library import LibraryScreen

        screen = object.__new__(LibraryScreen)
        screen.library = library
        said: dict[str, list[str]] = {"toast": [], "error": []}
        refreshed: list[str] = []
        screen._refresh_sidebar = lambda: refreshed.append("sidebar")
        screen.show_library = lambda restore=True: refreshed.append("library")
        screen._toast = lambda message, error=False: said["toast"].append(message)
        screen._error = lambda message: said["error"].append(message)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.EACCES, "الملف مقفول")

        library.delete_category = refuse  # type: ignore[method-assign]
        assert screen._apply_delete_category("رحلات") is False
        assert said["error"] and "لا صلاحية" in said["error"][0]
        assert said["toast"] == [], "قيل «حُذف» ولم يُحذف"
        # الشاشة تُعاد إلى ما هو على القرص، لا تبقى على حالة قديمة
        assert "sidebar" in refreshed and "library" in refreshed
    finally:
        library.close()
