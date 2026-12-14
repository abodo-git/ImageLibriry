"""قياس مساحة المعاينة لا يصفّر ما سحبه المستخدم.

قيست العلّة في بوابة ويندوز: `test_a_preview_that_arrives_keeps_a_zoomed_place`
سقط مرة بـ`_offset = [0.0, -92.8125]` بدل `[137.5, -92.8125]`، ومرّ في إعادة
إرسال نفس الـcommit. السبب في البرنامج لا في الاختبار: حين تصل المساحة الحقيقية
(`on_size_change`) والحجم القديم غير معروف بعد (صفر)، كان الفرع المكبَّر يكتب
**صفراً** في الإزاحة الأفقية — أي يلقي سحب المستخدم لأن قياساً سابقاً لم يقع.

الآن: الإزاحة تبقى حين لا يُعرف الحجم القديم، ثم تُقيَّد داخل النافذة.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1600, 1000), (40, 90, 140)).save(
        folder / "2026-09-01_101010.jpg"
    )
    return Library(root=tmp_path)


def test_an_unknown_old_fit_does_not_zero_the_pan(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        instance.show_detail(entry)
        fit = library.ensure_fit_thumbnail(entry)
        assert fit is not None
        instance._detail_viewport(entry, str(fit))
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        assert instance._zoom > 1.0
        before = list(instance._offset)
        assert before[0] != 0.0, before

        # الحجم القديم غير معروف، والمساحة الحقيقية تصل: الإزاحة تبقى.
        instance._fit_size = (0, 0)
        instance._detail_area_changed(SimpleNamespace(width=1100, height=760))

        assert instance._offset[0] != 0.0, (
            "صُفّرت الإزاحة الأفقية لأن الحجم القديم كان مجهولاً"
        )
        # والرأسي يُقاس بقاعدة التقييد لا هنا: صورة أصغر من النافذة تبقى داخلها.
        assert instance._zoom > 1.0
    finally:
        instance.thumbs.stop()
        library.close()
