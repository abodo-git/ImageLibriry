"""قاعدة: دفعة تفشل في خيطها تُغلق حوار التقدّم وتقول السبب.

قيس قبل الإصلاح (06:23) على زرّ «تحديث»: ``sqlite3.OperationalError`` من
``library.scan()`` خرج من معالج الزرّ كما هو، وبقي حوار التقدّم مفتوحاً
(«open dialogs of ours: [True]»)، ولم تُقل كلمة. في نافذة بلا console يُقرأ
ذلك كزرّ علّق: شريط تقدّم لا ينتهي، ولا سبب.

والأربعة الأخرى كانت على الشكل نفسه: كل واحدة تفتح حوار تقدّم وتنادي المكتبة
بلا حارس، فخطأ واحد من المكتبة يترك الحوار معلّقاً بلا كلمة.
"""

from __future__ import annotations

import errno
import sqlite3
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def said(page: FakePage) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def build(tmp_path: Path):
    root = tmp_path / "lib"
    for name, colour in (("p1.jpg", (10, 20, 30)), ("p2.jpg", (90, 20, 30))):
        path = root / "Data" / "a" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (80, 60), colour).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app.select_mode = True
    return app, page, library


def confirm_button(dialog: ft.AlertDialog) -> ft.FilledButton:
    """الزرّ الذي يبدأ العمل في حوار تأكيد: الأحمر الممتلئ، لا «إلغاء»."""
    return next(
        action for action in dialog.actions if isinstance(action, ft.FilledButton)
    )


def drive_refresh(app, library, boom, opened: list[int]) -> None:
    library.scan = boom  # type: ignore[method-assign]
    app._on_refresh(None)


def drive_rotate(app, library, boom, opened: list[int]) -> None:
    library.rotate_entries = boom  # type: ignore[method-assign]
    app._batch_rotate(None)


def drive_export(app, library, boom, opened: list[int]) -> None:
    library.export_entries = boom  # type: ignore[method-assign]
    app._batch_export(None)


def drive_delete(app, library, boom, opened: list[int]) -> None:
    library.trash_entries = boom  # type: ignore[method-assign]
    app._batch_delete(None)
    confirm_button(app.page.dialogs[-1]).on_click(None)


def drive_empty_trash(app, library, boom, opened: list[int]) -> None:
    library.trash(library.all_entries()[0])
    library.empty_trash = boom  # type: ignore[method-assign]
    app._trash_dialog()
    # كما يفعل المستخدم: «إفراغ السلة» ثم تأكيد «حذف نهائياً».
    confirm_button(app.page.dialogs[-1]).on_click(None)
    confirm_button(app.page.dialogs[-1]).on_click(None)


CASES = [
    ("تحديث المكتبة", drive_refresh),
    ("تدوير الصور", drive_rotate),
    ("تصدير الصور", drive_export),
    ("حذف الصور", drive_delete),
    ("تفريغ السلة", drive_empty_trash),
]


@pytest.mark.parametrize("name, drive", CASES, ids=[case[0] for case in CASES])
def test_a_failure_in_the_worker_is_said_and_the_dialog_closes(
    tmp_path: Path, name: str, drive
) -> None:
    app, page, library = build(tmp_path)
    opened: list[int] = []
    try:
        def boom(*args, **kwargs):
            # يقيس أن الحوار كان مفتوحاً حين فشل النداء: إغلاقُ حوارٍ لم يُفتح
            # ليس إصلاحاً، ونجاح الاختبار عليه لا يعني شيئاً.
            opened.append(len(app._open_dialogs))
            raise sqlite3.OperationalError("database is locked")

        drive(app, library, boom, opened)

        assert opened == [1], f"لم يُفتح حوار تقدّم قبل النداء: {opened}"
        # الحوار أُغلق: لا شيء يبقى معلّقاً على الشاشة.
        assert app._open_dialogs == [], app._open_dialogs
        assert not [item for item in page.dialogs if getattr(item, "open", False)]
        line = said(page)
        assert line, "لم تُقل كلمة عن الفشل"
        # ونصّ الخطأ الإنجليزي لا يُقرأ للمستخدم.
        assert "database is locked" not in line, line
    finally:
        library.close()


@pytest.mark.parametrize("name, drive", CASES, ids=[case[0] for case in CASES])
def test_a_full_disk_in_the_worker_names_the_reason(
    tmp_path: Path, name: str, drive
) -> None:
    app, page, library = build(tmp_path)
    try:
        def boom(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        drive(app, library, boom, [])

        assert app._open_dialogs == [], app._open_dialogs
        line = said(page)
        assert "القرص ممتلئ" in line, line
        assert "No space left" not in line, line
    finally:
        library.close()
