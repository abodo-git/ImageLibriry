"""قاعدة: منتقي لا يفتح يجب أن يقول ذلك داخل الحوار، لا أن يبدو الزر ميتاً.

المنتقي الأصلي يحتاج جلسة سطح مكتب (D-Bus). حيث لا توجد، كان الفشل يُكتب في
السجل ويُفتح له حوار خطأ خلف حوار الاستيراد المفتوح، فلا يرى المستخدم شيئاً:
يضغط «اختيار مجلد» فيبقى كل شيء كما هو، فيظنّ أن الزر لا يعمل.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft
from test_rotate_batch import FakePage

import main as app_module
from core import Library


class BrokenPicker:
    """منتقي يرفع كما يرفع في بيئة بلا جلسة: لا نافذة تفتح."""

    async def get_directory_path(self, **kwargs):
        raise RuntimeError("Connection failed: /run/user/1000/bus")


def build(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    log = tmp_path / "failures.log"
    monkeypatch.setenv("IMAGELIBRARY_FAILURE_LOG", str(log))
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.show_library()
    app.file_picker = BrokenPicker()
    return app, library, page, log


def test_a_failed_picker_says_so_inside_the_import_dialog(tmp_path: Path, monkeypatch) -> None:
    app, library, page, log = build(tmp_path, monkeypatch)
    try:
        app.open_import_dialog()
        assert page.dialogs, "حوار الاستيراد لم يُفتح"
        asyncio.run(app._pick_import_folder(None))
        note = getattr(app, "_import_pick_note", None)
        assert note is not None, "لا سطر في الحوار يقول إن المنتقي لم يفتح"
        assert note.value, "الحوار بقي صامتاً بعد فشل المنتقي"
        assert "منتقي" in note.value, f"السطر لا يذكر المنتقي: {note.value!r}"
        assert page.dialogs, "الحوار أُغلق، فلا يرى المستخدم الرسالة"
        assert log.exists() and log.read_text(encoding="utf-8").strip(), (
            "النصّ الخام لم يُسجَّل: الرسالة على الشاشة وحدها لا تُشخّص"
        )
    finally:
        library.close()
