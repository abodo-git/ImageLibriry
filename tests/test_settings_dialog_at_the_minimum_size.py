"""قاعدة: حوار مجلد المكتبة لا يفقد سطوره في أصغر نافذة مدعومة.

لماذا: محتواه عمود غير قابل للتمرير، فيه المسار، والمعاينات، وإعادة القراءة،
ومطابقة الألوان، وسلامة المكتبة، واختبار الأداء، وسطر مكان حفظ الاختيار.
عند 920x640 قيس أن المحتوى يُقطع أسفل صفّ الأزرار: صفّ «افحص المكتبة» ظهر
مقطوعاً تحت «إغلاق»، و«اختبار الأداء» وسطر مكان الحفظ لم يُرسمَا أصلاً. أي
أن الحوار الوحيد الذي يُوصل إلى مجلد المكتبة وإلى الصيانة كان يخفي قسمين
منه بلا كلمة ولا تمرير.

الحارس هنا يقيس ما يُقاس بلا شاشة: أن الحوار يُطلب قابلاً للتمرير، وأن
المحتوى نفسه هو العمود الذي يبنيه. الوصول الفعلي بالعجلة يُقاس على الشاشة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def library_with(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1600, 1000), (40, 90, 140)).save(folder / "2026-09-01_101010.jpg")
    return Library(root=tmp_path)


def open_settings(tmp_path: Path):
    page = FakePage()
    instance = app_module.ImageLibraryApp(
        page, library=library_with(tmp_path), auto_scan=False
    )
    instance.open_library_dialog()
    return instance, page


def test_the_library_dialog_scrolls_so_no_section_is_lost(tmp_path: Path) -> None:
    instance, page = open_settings(tmp_path)
    try:
        assert page.dialogs, "لم يُعرض حوار مجلد المكتبة"
        dialog = page.dialogs[-1]
        assert dialog.scrollable is True
        # المحتوى نفسه هو عمود السطور، لا صندوق مقصوص
        assert isinstance(dialog.content, ft.Column)
        titles = [
            control.value
            for control in dialog.content.controls
            if isinstance(control, ft.Text)
        ]
        assert "سلامة المكتبة" in titles
        assert "اختبار الأداء" in titles
        assert any("يُحفظ اختيارك في" in title for title in titles)
    finally:
        instance.thumbs.stop()
        instance.library.close()
