"""قاعدة واحدة تُقاس على كل دفعة: الغائب يُتخطّى ويُسمّى، ولا يُعدّ فاعلاً.

هذه القاعدة أُصلحت في ستة مواضع على ست وحدات (تدوير، تصدير، حذف إلى السلة،
قص، نقل إلى تصنيف، حذف تصنيف)، وكل موضع كان يُصلَح وحده لأن لا شيء يقيس
القاعدة على الجميع. هذا الجدول يقيسها مرة واحدة: لكل دفعة، صورة واحدة ملفها
غائب، والجملة يجب أن تسمّيها وتقول إنها غائبة، وألا تقول «تعذّرت» عنها.

حدّ الحارس: يقيس الدفعات المسجّلة في الجدول أدناه. دفعة جديدة لا تُقاس حتى
تُضاف إليه — وهذا مكتوب هنا ليكون معلوماً لا مكتشفاً.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    folder = root / "Data" / "رحلة"
    folder.mkdir(parents=True)
    for index in (1, 2, 3):
        Image.new("RGB", (80, 60), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    return Library(root=root, scan_now=True)


def said(page) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def run_rotate(app, page, library, victim) -> str:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app._batch_rotate(None)
    return said(page)


def run_export(app, page, library, victim) -> str:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app._batch_export(None)
    return said(page)


def run_delete(app, page, library, victim) -> str:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app._batch_delete(None)
    dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))
    confirm = next(
        action for action in dialog.actions if isinstance(action, ft.FilledButton)
    )
    confirm.on_click(None)
    return said(page)


def run_crop(app, page, library, victim) -> str:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app._batch_crop(None)
    return said(page)


def run_move(app, page, library, victim) -> str:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    return app._move_selection_to("وجهة")


def run_delete_category(app, page, library, victim) -> str:
    return app._delete_category_now("رحلة")


def run_correct_dates(app, page, library, victim) -> str:
    report = library.correct_dates(list(library.all_entries()), source="exif")
    return app._date_report_line(report, "بياناتها")


def run_rename_category(app, page, library, victim) -> str:
    app._rename_category_dialog("رحلة")
    dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))
    dialog.content.controls[0].value = "وجهة"
    dialog.actions[1].on_click(None)
    return said(page)


BATCHES = {
    "تدوير": run_rotate,
    "تصدير": run_export,
    "حذف إلى السلة": run_delete,
    "قص": run_crop,
    "نقل إلى تصنيف": run_move,
    "حذف تصنيف": run_delete_category,
    "تصحيح التاريخ": run_correct_dates,
    "إعادة تسمية التصنيف": run_rename_category,
}


@pytest.mark.parametrize("name", sorted(BATCHES))
def test_the_gone_file_is_skipped_and_named(name: str, tmp_path: Path) -> None:
    library = make_library(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        victim = library.all_entries()[0]
        victim.path.unlink()

        line = BATCHES[name](app, page, library, victim)

        assert line, f"{name}: لا كلمة بعد الفعل"
        assert GONE_FILE in line, f"{name}: لم يُقل إن الملف غائب: {line}"
        assert victim.name in line, f"{name}: الغائب لم يُسمَّ: {line}"
        assert "تعذّرت" not in line, f"{name}: الغائب عُدّ فاشلاً: {line}"
    finally:
        app.thumbs.stop()
        library.close()
