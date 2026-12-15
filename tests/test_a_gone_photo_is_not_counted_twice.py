"""صورة واحدة في تحذيرين متناقضين: «ملفها مفقود» و«مصغرتها تعذّرت».

قيس (23:48): صورة سُجّل فشل مصغرتها، ثم ذهب ملفها من خارج البرنامج. الشريط
قال الأمرين معاً:

    «ملفاتها مفقودة من Data: صورة واحدة …»
    «تعذّر تجهيز المصغرات: صورة واحدة. أول سبب: الملف ليس صورة يمكن قراءتها.»

فالصورة الواحدة عُدّت مرتين، والسبب في الثاني عن ملف ليس في القرص: زرّ «إعادة
المحاولة» الذي يعد به لا يفعل شيئاً، والسبب يقول «ليست صورة يمكن قراءتها» عن
ملف لا وجود له. وسجلّ الفشل يبقى في الجدول (فإن عاد الملف عاد السبب صحيحاً)،
وإنما لا يُعدّ ما ليس في المكتبة.

والمثل في بصمة الألوان: صورة ذهب ملفها كانت تُعدّ في قسم الألوان.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def alert_text(alert) -> str:
    texts: list[str] = []
    stack = [alert]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            texts.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(texts)


def test_a_gone_photo_is_in_one_alert_not_two(tmp_path: Path) -> None:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (200, 40, 40)).save(folder / "p1.jpg", quality=90)
    Image.new("RGB", (120, 90), (40, 200, 40)).save(folder / "p2.jpg", quality=90)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        library.record_thumb_failure("a/p1.jpg", "cannot identify image file")
        library.record_colour_failure("a/p1.jpg", "cannot identify image file")
        (folder / "p1.jpg").unlink()
        library.scan()

        # السجلّ باقٍ في الجدول: عودة الملف تُعيد السبب صحيحاً.
        rows = library.conn.execute("SELECT rel_path FROM thumb_failures").fetchall()
        assert [row["rel_path"] for row in rows] == ["a/p1.jpg"]

        # ولا يُعدّ في الشريط ولا في قسم الألوان.
        app._thumb_failures = library.thumb_failure_map()
        app._rebuild_alerts()
        said = [alert_text(alert) for alert in app._alerts_area.controls]
        assert any("ملفاتها مفقودة" in text for text in said), said
        assert not any("تعذّر تجهيز المصغرات" in text for text in said), said
        assert library.count_colour_failures() == 0
        assert library.colour_failure_map() == {}
    finally:
        library.close()


def test_a_photo_in_the_library_is_still_counted(tmp_path: Path) -> None:
    """الشرط الجديد لا يُسقط صورة موجودة: سببها يُقرأ كما كان."""
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (200, 40, 40)).save(folder / "p1.jpg", quality=90)
    library = Library(root=tmp_path)
    try:
        library.record_thumb_failure("a/p1.jpg", "cannot identify image file")
        library.record_colour_failure("a/p1.jpg", "cannot identify image file")
        assert library.thumb_failure_map() == {"a/p1.jpg": "cannot identify image file"}
        assert library.count_colour_failures() == 1
    finally:
        library.close()
