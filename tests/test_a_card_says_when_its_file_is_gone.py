"""بطاقة صورة حُذف ملفها من خارج البرنامج تقول ذلك قبل الضغط.

قيس قبل الإصلاح: حُذف ملف من Data بلا مسح، فبقيت الشاشة تقول «المعروض في
«الكل»: 3 صور» وتعرض بطاقة ثالثة بلا علامة — الفهرس يقول ``status='ok'`` حتى
يفحص القرص من جديد. فمن ضغط البطاقة اكتشف الأمر بعد الفتح، لا قبله.

والسؤال عن القرص يقع على البطاقات المرسومة فقط (صفحة واحدة)، لا على المكتبة
كلها: صفّ واحد لكل بطاقة معروضة، لا مئة ألف سؤال عند كل رسم.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library
from ui.library import file_is_there, missing_files_phrase


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda: None)


class FakePage:
    def __init__(self) -> None:
        self.dialogs: list[object] = []
        self.added = None
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = type(
            "W",
            (),
            {"width": 1200, "height": 850, "min_width": 920, "min_height": 640},
        )()
        self.services = type("S", (), {})()

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            found.append(node.value)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def library_with_two(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    for index in (1, 2):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (160, 120), (index * 60, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def test_the_card_of_a_vanished_file_says_so_and_a_present_one_does_not(
    tmp_path: Path,
) -> None:
    library = library_with_two(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        gone = library.entries["a/p1.jpg"]
        here = library.entries["a/p2.jpg"]
        assert file_is_there(here) is True
        assert file_is_there(gone) is True  # قبل الحذف: الاثنان في مكانهما

        gone.path.unlink()
        assert file_is_there(gone) is False

        said_gone = texts(app._card(gone))
        assert "ملفها غائب" in said_gone, said_gone

        said_here = texts(app._card(here))
        assert "ملفها غائب" not in said_here, said_here
    finally:
        library.close()


def test_the_badge_does_not_hide_the_thumbnail_reason_for_a_present_file(
    tmp_path: Path,
) -> None:
    """ملف موجود ومصغرته غائبة: الشارة تقول «بدون مصغرة»، لا «ملفها غائب»."""
    library = library_with_two(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        entry = library.entries["a/p2.jpg"]
        entry.thumb_path.unlink(missing_ok=True)
        said = texts(app._card(entry))
        assert "بدون مصغرة" in said, said
        assert "ملفها غائب" not in said, said
    finally:
        library.close()


def test_the_count_line_says_how_many_shown_files_are_gone(tmp_path: Path) -> None:
    """«المعروض: 2 صور» تُقرأ «عندي صورتان»؛ فحين يكون ملفها غائباً يُقال."""
    library = library_with_two(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app.show_library()
        assert "غائب" not in app.count_text.value, app.count_text.value
        assert app.count_text.value.startswith("المعروض في «الكل»"), app.count_text.value

        library.entries["a/p1.jpg"].path.unlink()
        app._refresh_list(update=False)
        assert app.count_text.value.endswith("، منها ملف واحد غائب"), (
            app.count_text.value
        )

        library.entries["a/p2.jpg"].path.unlink()
        app._refresh_list(update=False)
        assert app.count_text.value.endswith("، منها ملفان غائبان"), (
            app.count_text.value
        )
    finally:
        library.close()


def test_the_phrase_reads_in_arabic_for_every_count() -> None:
    assert missing_files_phrase(1) == "ملف واحد غائب"
    assert missing_files_phrase(2) == "ملفان غائبان"
    assert missing_files_phrase(3) == "3 ملفات غائبة"
    assert missing_files_phrase(10) == "10 ملفات غائبة"
    assert missing_files_phrase(11) == "11 ملفاً غائباً"
