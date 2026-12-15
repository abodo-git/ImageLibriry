"""قسم الألوان كان يعرض سبب الفشل بالإنجليزية كما كتبه النظام.

قيس (23:22): صورة تعذّرت بصمتها اللونية، فقرأ صاحب المكتبة في الإعدادات:

    «صورة واحدة تعذّرت قراءة بصمتها اللونية، فلا تظهر في «قريبة لوناً».
     أول سبب: cannot identify image file»

والسبب نفسه في شريط المصغرات يُترجم: «أول سبب: الملف ليس صورة يمكن قراءتها»
(`reason_text`). فالشاشة العربية كانت تعرض نصّ نظام إنجليزياً في موضع،
وتترجمه في موضع آخر — والمشروع يقول إنه لا نصّ نظام على الشاشة ولو لم يعرفه
البرنامج. وللسبب المتروك بالإنجليزية أثر عملي: من لا يقرأ الإنجليزية لا يعرف
أن الخطوة التالية إعادة تصدير الصورة.

والصفّ يُقرأ هنا من الشاشة نفسها (`_colour_failure_lines`)، والفحص يطلب ألّا
يحمل السطر حرفاً لاتينياً: كل سبب غير مترجم يحمل حروفاً، فالسطر الخالي منها
سطر لا يعرض نصّ نظام.
"""

from __future__ import annotations

import re
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

LATIN = re.compile(r"[A-Za-z]")
KNOWN = "cannot identify image file"
ARABIC = "الملف ليس صورة يمكن قراءتها"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_app(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (200, 40, 40)).save(folder / "p1.jpg", quality=92)
    Image.new("RGB", (120, 90), (40, 200, 40)).save(folder / "p2.jpg", quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def test_a_known_colour_failure_is_said_in_arabic(tmp_path: Path) -> None:
    app, library = make_app(tmp_path)
    try:
        library.record_colour_failure("a/p2.jpg", KNOWN)
        lines = app._colour_failure_lines()
        assert lines, "لا سطر لصورة تعذّرت بصمتها"
        said = " ".join(line.value for line in lines if isinstance(line, ft.Text))
        assert ARABIC in said, said
        assert not LATIN.search(said), "نصّ نظام على الشاشة: " + said
    finally:
        library.close()


def test_an_unknown_colour_failure_says_the_reason_is_unknown(tmp_path: Path) -> None:
    app, library = make_app(tmp_path)
    try:
        library.record_colour_failure("a/p2.jpg", "Something happened in libjpeg")
        lines = app._colour_failure_lines()
        said = " ".join(line.value for line in lines if isinstance(line, ft.Text))
        assert "السبب غير معروف" in said, said
        assert not LATIN.search(said), "نصّ نظام على الشاشة: " + said
    finally:
        library.close()
