"""قاعدة: إعادة التسمية لا تقول «استُكملت» إلا إذا كانت محاولة سابقة وقعت.

قيس قبل الإصلاح (15:51): **كل** إعادة تسمية عادية كانت تقول «أصبح اسم التصنيف
«b»، وانتقلت معه صورتان (استُكملت إعادة تسمية كانت قد انقطعت)». السبب أن
الشرط كان ``report.already > 0``، و``already`` يعدّ الصفوف التي وجدت ملفها في
المسار الجديد — ونقل المجلد نفسه يحملها كلها، فكل إعادة تسمية ناجحة تبدو
استكمالاً لانقطاع لم يقع.

والدليل الصحيح على محاولة سابقة: المجلد القديم غير موجود والمجلد الجديد موجود
عند البدء. وهو ما يحمله ``report.resumed``.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_rename_category_resumable import make_library, rows_by_rel
from test_ui_flows import FakePage

import main as app_module
from core import UserFacingValueError


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def said(page) -> str:
    texts = [
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    ]
    return texts[-1] if texts else ""


def rename_through_the_dialog(instance, page, old: str, new: str) -> None:
    instance._rename_category_dialog(old)
    dialog = page.dialogs[-1]
    dialog.content.controls[0].value = new
    dialog.actions[1].on_click(None)


def test_a_fresh_rename_does_not_claim_a_previous_attempt(tmp_path: Path) -> None:
    library = make_library(tmp_path, names=("one", "two"))
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    try:
        rename_through_the_dialog(instance, page, "a", "b")

        report = library.last_rename
        assert report.resumed is False, report
        line = said(page)
        assert "وانتقلت معه صورتان" in line, line
        assert "استُكملت" not in line, f"ادّعى انقطاعاً لم يقع: {line}"
        assert all(rel.startswith("b/") for rel in rows_by_rel(library))
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_repair_says_it_is_a_repair(tmp_path: Path, monkeypatch) -> None:
    library = make_library(tmp_path, names=("one", "two"))
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    real = library._carry_derived
    hits = {"n": 0}

    def flaky(old_rel, new_rel, card, fit):
        hits["n"] += 1
        if hits["n"] == 1:
            raise OSError(13, "Permission denied", str(old_rel))
        return real(old_rel, new_rel, card, fit)

    monkeypatch.setattr(library, "_carry_derived", flaky)
    try:
        with pytest.raises(UserFacingValueError):
            library.rename_category("a", "b")

        rename_through_the_dialog(instance, page, "a", "b")

        report = library.last_rename
        assert report.resumed is True, report
        line = said(page)
        assert "استُكملت إعادة تسمية كانت قد انقطعت" in line, line
        assert all(rel.startswith("b/") for rel in rows_by_rel(library))
    finally:
        instance.thumbs.stop()
        library.close()
