"""جرد الأزرار يقيس ما يقول إنه يقيسه: يتخطّى المخفي، ويرى تغيّر الهندسة.

قيس (06:35 ثم 06:59) أن الجرد نفسه كان له عيبان يقلبان جدوله:
- كان يضغط أزراراً `visible=False` («إيقاف»، «نسخ المسار») ويسمّيها «لا أثر ولا
  كلمة»، وهي لا تُعرض فلا تُضغط أصلاً؛
- وكان يقرأ النصّ وحده، فزرّ يكبّر الصورة أو يحرّك إطار القص يُقرأ «silent» وهو
  يعمل. وأزرار نافذة الألوان كانت تُجمع بلا اسم (content ليس نصاً) فتسقط من
  الجرد كأنها غير موجودة.

هذه الحارسات تقيس الأداة لا التطبيق: نتيجة التصنيف نفسها.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import flet as ft
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import writable_inventory as inv  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


@pytest.fixture()
def pristine(tmp_path: Path) -> Path:
    root = tmp_path / "lib"
    for index in range(2):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 90), (30, 90, 160 + index)).save(path)
    inv.build_pristine(root)
    yield root
    shutil.rmtree(root, ignore_errors=True)


def test_a_hidden_button_is_not_pressed_and_is_not_called_silent(
    pristine: Path,
) -> None:
    outcome, why = inv.press_once(pristine, "settings", "نسخ المسار")
    assert outcome == "hidden", (outcome, why)
    assert "visible" in why or "معروض" in why, why


def test_a_change_in_geometry_is_not_called_silent(pristine: Path) -> None:
    """«1:1» يضبط إطار القص ولا يكتب نصاً: تغيّر هندسة، لا صمت."""
    outcome, why = inv.press_once(pristine, "crop", "1:1")
    assert outcome == "screen", (outcome, why)


def test_a_colour_dialog_button_has_a_name(pristine: Path) -> None:
    app, page, library = inv.new_app(pristine)
    try:
        labels = [label for label, _ in inv.collect(inv.render(app, "colour"))]
    finally:
        library.close()
    assert "إضافة لون" in labels, labels
    assert "التقاط لون" in labels, labels


def test_a_button_that_needs_another_state_is_measured_in_that_state(
    pristine: Path,
) -> None:
    """«تصغير» عند تكبير 1.0 لا يفعل شيئاً؛ الجرد يكبّر أولاً ثم يقيسه."""
    outcome, why = inv.press_once(pristine, "detail", "تصغير")
    assert outcome != "silent", (outcome, why)


def test_the_crop_box_buttons_are_measured_with_a_smaller_box(
    pristine: Path,
) -> None:
    outcome, why = inv.press_once(pristine, "crop", "تحديد الكل")
    assert outcome == "screen", (outcome, why)


def test_a_button_without_a_name_is_still_pressed_and_named_by_its_kind(
    pristine: Path,
) -> None:
    """صفّ السلة أيقونة وعدد: كان يُسقط من الجرد بلا اسم، فلم يُضغط قط."""
    app, page, library = inv.new_app(pristine)
    try:
        labels = [label for label, _ in inv.collect(inv.render(app, "library"))]
    finally:
        library.close()
    assert any("بلا اسم" in label for label in labels), labels
    assert "السلة" in labels, labels


def test_the_inventory_keeps_the_users_settings_out_of_it(
    pristine: Path, monkeypatch
) -> None:
    """قيس (07:50): الجرد كتب سبعة `selftest-*.log` في إعدادات المستخدم الحقيقية،
    وحالة محفوظة هناك غيّرت ما يُبنى في التشغيل التالي."""
    import core

    monkeypatch.setenv("XDG_CONFIG_HOME", str(pristine.parent / "restore-me"))
    monkeypatch.setenv("APPDATA", str(pristine.parent / "restore-me-too"))
    app, page, library = inv.new_app(pristine)
    try:
        settings = core.settings_file()
        assert str(settings).startswith(str(pristine.parent)), settings
        assert "ImageLibriry" in str(settings), settings
    finally:
        library.close()


def settings_snapshot() -> dict[str, tuple[int, int]]:
    """ملفات مجلد إعدادات البرنامج الحقيقي: الاسم والحجم ووقت التعديل."""
    import core

    folder = core.settings_file().parent
    if not folder.exists():
        return {}
    return {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in folder.iterdir()
        if path.is_file()
    }


def test_a_run_of_the_inventory_leaves_the_real_settings_folder_untouched(
    pristine: Path,
) -> None:
    """القياس كان يُطبع ويُقارن بالعين (17 قبل و17 بعد). صار حكماً.

    والضغطات المختارة هي التي كانت تكتب هناك: «ابدأ اختبار الأداء» يكتب
    `selftest-*.log`، و«افحص المكتبة» و«إضافة صورة» يفتحان حوارات، وصفّ السلة
    يقرأ الإعدادات. ويُقارن الوقت أيضاً لا العدد وحده: كتابة فوق ملف قائم
    تُبقي العدد كما هو.
    """
    before = settings_snapshot()
    for screen, label in (
        ("settings", "ابدأ اختبار الأداء"),
        ("settings", "افحص المكتبة"),
        ("library", "إضافة صورة"),
        ("trash", "إفراغ السلة (0)"),
    ):
        inv.press_once(pristine, screen, label)
    after = settings_snapshot()
    assert after == before, (before, after)


def test_the_windows_settings_path_is_redirected_too(
    pristine: Path, monkeypatch
) -> None:
    """عزل `XDG_CONFIG_HOME` وحده ترك ويندوز يكتب في إعدادات المستخدم."""
    import core

    monkeypatch.setattr("sys.platform", "win32")
    app, page, library = inv.new_app(pristine)
    try:
        settings = core.settings_file()
    finally:
        library.close()
    assert str(settings).startswith(str(pristine.parent)), settings


def test_the_trash_rows_are_measured_from_a_trash_that_has_rows(
    pristine: Path,
) -> None:
    """زرّ يُرى مع سلة فارغة فقط لم يُقَس (طلب Main، 08:12)."""
    from ui.base import walk_controls

    app, page, library = inv.new_app(pristine)
    try:
        app._show_trash_dialog()
        texts = [
            getattr(node, "value", "")
            for node in walk_controls(page.dialogs[-1])
            if isinstance(getattr(node, "value", ""), str)
        ]
        labels = [label for label, _ in inv.collect(list(page.dialogs[-1:]))]
    finally:
        library.close()
    assert any("ملفها غير موجود على القرص" in text for text in texts), texts
    assert any(label.startswith("استعادة") for label in labels), labels
    assert any(label.startswith("حذف نهائي") for label in labels), labels


def test_the_restore_row_puts_the_file_back(pristine: Path) -> None:
    outcome, why = inv.press_once(pristine, "trash", "استعادة")
    assert outcome == "wrote+said", (outcome, why)
    assert "Data/" in why and "Trash/" in why, why


def test_the_permanent_delete_row_removes_files(pristine: Path) -> None:
    """الضغط على «حذف نهائياً» في التأكيد على نسخة مؤقتة: يحذف ولا يترك شيئاً."""
    outcome, why = inv.press_once(pristine, "trash-confirm", "حذف نهائياً")
    assert outcome == "wrote+said", (outcome, why)
    assert "أُزيل" in why, why
