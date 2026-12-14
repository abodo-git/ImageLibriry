"""قاعدة: نقل المحدد يفشل في المنتصف، فيُقال ما بقي، ويبقى الفهرس مطابقاً للقرص.

السؤال الذي يجيب عنه هذا الملف أولاً: النقل يمسّ الملف على القرص أم الفهرس
وحده؟ الجواب: القرص. ``move_to_category`` ينقل الملف ومصغرته وبطاقته بـ
``shutil.move`` ثم يكتب الصفّ، وإن فشلت الكتابة أعاد الملف إلى مكانه.

والحالة التي تُفسد شيئاً هي الفشل في المنتصف: نصف الصور انتقلت ونصفها لم
ينتقل. عندها يجب أن يبقى كل ملف في مكان واحد معروف، وأن يقول السطر أيّ صورة
تعذّرت ولماذا — لا «نُقلت 3» وقد بقي واحد في مكانه.
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

COLORS = [(30, 90, 160), (200, 40, 40), (40, 160, 60)]


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_three(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for index, color in enumerate(COLORS, start=1):
        Image.new("RGB", (120, 90), color).save(folder / f"IMG_000{index}.jpg")
    library = Library(root=tmp_path)
    library.scan()
    return library


def build(library: Library):
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    return app


def test_the_move_moves_the_file_and_not_only_the_row(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        app = build(library)
        entry = next(
            entry for entry in library.all_entries() if entry.rel_path == "a/IMG_0001.jpg"
        )
        app.selected = {entry.rel_path: entry}
        before_bytes = (tmp_path / "Data" / "a" / "IMG_0001.jpg").read_bytes()

        app._move_selection_to("b")

        assert not (tmp_path / "Data" / "a" / "IMG_0001.jpg").exists(), (
            "الصفّ تغيّر والملف ما زال في مكانه"
        )
        moved = tmp_path / "Data" / "b" / "IMG_0001.jpg"
        assert moved.exists() and moved.read_bytes() == before_bytes
        assert library.row("a/IMG_0001.jpg") is None
        assert library.row("b/IMG_0001.jpg") is not None
    finally:
        library.close()


def test_a_move_that_fails_in_the_middle_says_what_is_left(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        app = build(library)
        victim = "a/IMG_0002.jpg"
        victim_bytes = (tmp_path / "Data" / "a" / "IMG_0002.jpg").read_bytes()
        real = library.move_to_category

        def flaky(entry, category):
            if entry.rel_path == victim:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real(entry, category)

        library.move_to_category = flaky  # type: ignore[method-assign]

        line = app._move_selection_to("b")

        # ما انتقل انتقل على القرص، وما فشل بقي في مكانه ببايتاته.
        for name in ("IMG_0001.jpg", "IMG_0003.jpg"):
            assert (tmp_path / "Data" / "b" / name).exists(), name
            assert not (tmp_path / "Data" / "a" / name).exists(), name
        assert (tmp_path / "Data" / "a" / "IMG_0002.jpg").read_bytes() == victim_bytes
        assert library.row(victim) is not None and library.row(victim)["status"] == "ok"
        assert library.row("b/IMG_0002.jpg") is None, "الصفّ انتقل والملف لم ينتقل"

        # والسطر يقول الاثنين: ما نُقل وما بقي، وباسم الباقي وسببه.
        assert "نُقلت صورتان" in line, line
        assert "تعذّرت صورة واحدة" in line, line
        # الاسم المعروض على البطاقة («IMG_0002») هو ما يعرفه صاحبه من الشاشة.
        assert "IMG_0002" in line, line
        assert "صلاحية" in line, line

        # والفهرس يطابق القرص بعد نصف نقل: لا صفّ بلا ملف ولا ملف بلا صفّ.
        report = library.integrity_report()
        assert report.missing == [], report.missing
        assert report.untracked == [], report.untracked
    finally:
        library.close()
