"""قاعدة: التحذير الذي يصف حالة يُبنى من الحالة عند كل رسم.

قيست العلّة قبل الإصلاح: ``Library._open`` يضع تقرير الفهرس التالف في
``notices`` داخل ``__init__`` - أي قبل أن توجد النافذة - و``_build_alerts``
يفرغ ``notices`` بعد بنائه. فأول إعادة بناء للشريط (مؤقت التهدئة بعد ثانيتين،
أو فشل مصغرة) كانت تمحو التحذير نهائياً. والاختبار القديم كان يقرأ الشجرة
قبل المؤقت، فيمرّ لأنه سبق العلّة لا لأنها غائبة.

ما يُقاس هنا: أن التحذير يبقى بعد إعادة بناء صريحة، وأن زوال السبب يزيله،
وأن رسالة الحدث الواحد تبقى حتى يخفيها المستخدم بنفسه.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_broken_index import break_index, library_with_one_photo
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """بلا صفحة حقيقية: تحديث أي عنصر لا معنى له، ورميه يخفي المسار الحقيقي."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def texts(control) -> str:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(found)


def test_the_corrupt_index_notice_survives_a_rebuild(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "تالف" in texts(instance.root.content)
        # إعادة بناء الشريط كما يفعلها مؤقت التهدئة تماماً
        instance._refresh_alerts()
        assert "تالف" in texts(instance.root.content), "أعاد البناء ومحا التحذير"
        instance._refresh_alerts()
        assert "تالف" in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_resolved_condition_takes_its_notice_with_it(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    library.record_thumb_failure("d/2026-01-01_030405.jpg", "cannot identify image file")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance._refresh_list()
        assert "تعذّر تجهيز المصغرات" in texts(instance.root.content)
        # زال السبب: الشرط لم يعد قائماً، فيجب ألا يبقى نسخة قديمة في الشريط
        library.clear_thumb_failures()
        instance._refresh_list()
        instance._refresh_alerts()
        assert "تعذّر تجهيز المصغرات" not in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_one_off_event_stays_until_the_user_hides_it(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    library.notices.append("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "library.json" in texts(instance.root.content)
        instance._refresh_alerts()
        assert "library.json" in texts(instance.root.content), "أعاد البناء ومحا الحدث"
        instance._dismiss_notice("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
        assert "library.json" not in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()
