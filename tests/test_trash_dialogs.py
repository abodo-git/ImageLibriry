"""قاعدة: الاستعادة لا تقول «استُعيدت» قبل أن تقع، ولا تصمت حين تفشل.

الاستعادة هي ما يفعله من فقد شيئاً أصلاً، فهي أوّل ما يُضغط عند الخسارة.
وكانت تمسك ``ValueError`` وحده: نقل الملف يفشل بـ``OSError`` فيخرج الاستثناء
إلى سطر لا يقرأه أحد، ويبقى الملف في السلة بلا كلمة.
"""

from __future__ import annotations

import errno
from pathlib import Path

from PIL import Image

from core import Library


def screen_for_trash(library: Library):
    """شاشة السلة بلا صفحة: ما يُقاس هنا قرار الاستعادة ورسالته."""
    from ui.trash import TrashScreen

    screen = object.__new__(TrashScreen)
    screen.library = library
    said: dict[str, list[str]] = {"toast": [], "error": [], "library": []}
    screen._toast = lambda message, error=False: said["toast"].append(message)
    screen._error = lambda message: said["error"].append(message)
    screen.show_library = lambda: said["library"].append("library")
    return screen, said


def trashed_library(tmp_path: Path) -> tuple[Library, Path]:
    path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    library.trash(library.entries["a/2026-09-01_101010.jpg"])
    return library, path


def test_a_failed_restore_says_why_and_leaves_the_photo_in_the_trash(
    tmp_path: Path,
) -> None:
    library, path = trashed_library(tmp_path)
    try:
        entry = library.trashed_entries()[0]
        screen, said = screen_for_trash(library)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.ENOSPC, "القرص ممتلئ")

        library.restore_from_trash = refuse  # type: ignore[method-assign]
        assert screen._apply_restore(entry) is False
        assert said["error"], "لم يُقل للمستخدم شيئاً"
        assert "القرص ممتلئ" in said["error"][0]
        assert said["toast"] == [], "قيل «تمت استعادة» ولم تُستعد"
        assert not path.exists()
        assert library.row("a/2026-09-01_101010.jpg")["status"] == "trashed"
    finally:
        library.close()


def test_a_real_restore_says_it_once_and_brings_the_photo_back(tmp_path: Path) -> None:
    library, path = trashed_library(tmp_path)
    try:
        entry = library.trashed_entries()[0]
        screen, said = screen_for_trash(library)
        assert screen._apply_restore(entry) is True
        assert said["error"] == []
        assert said["library"] == ["library"]
        assert said["toast"] == [f"تمت استعادة «{entry.name}»"]
        assert path.exists()
        assert library.row("a/2026-09-01_101010.jpg")["status"] == "ok"
    finally:
        library.close()


def test_a_failed_permanent_delete_from_the_trash_says_so(tmp_path: Path) -> None:
    library, path = trashed_library(tmp_path)
    try:
        entry = library.trashed_entries()[0]
        screen, said = screen_for_trash(library)

        def refuse(*_args, **_kwargs):
            raise OSError(errno.EACCES, "الملف مقفول")

        library.purge = refuse  # type: ignore[method-assign]
        assert screen._apply_purge(entry) is False
        assert said["error"] and "لا صلاحية" in said["error"][0]
        assert said["toast"] == [], "قيل «حُذفت نهائياً» ولم تُحذف"
        assert library.row("a/2026-09-01_101010.jpg")["status"] == "trashed"
    finally:
        library.close()
