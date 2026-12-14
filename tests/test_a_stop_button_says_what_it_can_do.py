"""زر الإيقاف: يوقف فعلاً، ويقول إنه ينتظر الصورة الحالية، لا إنه أوقف.

زر إيقاف لا يوقف يجعل صاحبه يغلق النافذة في منتصف عمل — أسوأ من غياب الزر.
والقاعدة: زر لا يستطيع الإيقاف فوراً يقول «سيقف بعد الصورة الحالية»، ولا
يتظاهر بأنه أوقف. والاختبار يقيس الأمرين معاً: العلم يُضبط، والكلمة تُقال.

والحالتان المقيسة هنا هما زرّا الإيقاف في حوارَي التقدّم: حوار الدفعات
(``stop_progress``) وحوار الاستيراد (``_cancel_import``).
"""

from __future__ import annotations

import threading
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


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (200, 150), (40, 90, 160)).save(folder / "p.jpg", quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def test_the_batch_stop_sets_the_flag_and_says_it_waits(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        stop = threading.Event()
        count = ft.Text("0 من 10")

        app.stop_progress(stop, count)

        assert stop.is_set(), "الزر لم يضبط علم الإيقاف"
        assert "بعد الصورة الحالية" in count.value, count.value
    finally:
        library.close()


def test_the_import_stop_sets_the_flag_and_says_it_waits(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        app._import_stop = threading.Event()
        app._import_status = ft.Text("جارٍ فحص المجلد …")

        app._cancel_import()

        assert app._import_stop.is_set(), "الزر لم يضبط علم الإيقاف"
        assert "بعد الصورة الحالية" in app._import_status.value, app._import_status.value
    finally:
        library.close()


def test_the_import_stop_without_an_import_says_nothing_and_raises_nothing(
    tmp_path: Path,
) -> None:
    """ضدّ المبالغة: ضغط الإيقاف حين لا استيراد جارٍ لا يُسقط شيئاً."""
    app, library = build(tmp_path)
    try:
        app._import_stop = None
        app._import_status = None
        app._cancel_import()
    finally:
        library.close()
