"""تاريخ الصورة: يُقال من أين جاء، ويُصحَّح بيد صاحبه.

كان في لوحة التفاصيل سطر واحد يقول إن التاريخ من وقت تعديل الملف، وصمتٌ في
الحالتين الأخريين - والاسمان يظهران بشكل واحد على الشاشة. وأثقل ما في الصمت
أن اسم الملف يسبق EXIF في الفحص: صورة اسمها يحمل تاريخاً وبياناتها تحمل
تاريخاً آخر تُعرض بتاريخ الاسم، بلا كلمة تقول ذلك. وسطرٌ يشخّص بلا سبيل إلى
التصحيح تشخيص بلا علاج، و``set_date`` و``reread_date`` كانتا في المنطق بلا
مستدعٍ في الواجهة.

والحقل لا يخترع ساعة: تاريخ بلا وقت يبقى وقته مجهولاً، فلا يُعرض «00:00» على
صورة لا نعرف ساعتها.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, parse_date_input, parse_timestamp_parts


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, name: str = "2026-05-01_101010.jpg") -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), (30, 90, 160)).save(folder / name)
    return Library(root=root)


def open_detail(library: Library, rel_path: str):
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    entry = library.entries[rel_path]
    app.show_detail(entry)
    return app, entry


def walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def texts(app) -> list[str]:
    return [
        control.value
        for control in walk(app.root.content)
        if isinstance(control, ft.Text) and isinstance(control.value, str)
    ]


def date_lines(app) -> dict[str, bool]:
    """السطران بحسب ما إذا كانا ظاهرين فعلاً."""
    found: dict[str, bool] = {}
    for control in walk(app.root.content):
        if not isinstance(control, ft.Text) or not isinstance(control.value, str):
            continue
        if control.value.startswith("هذا التاريخ من اسم الملف"):
            found["name"] = bool(control.visible)
        elif control.value.startswith("هذا التاريخ من وقت تعديل الملف"):
            found["mtime"] = bool(control.visible)
        elif control.value.startswith("لا يُعرف من أين جاء هذا التاريخ"):
            found["unknown"] = bool(control.visible)
    return found


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("name", {"name": True, "mtime": False, "unknown": False}),
        ("exif", {"name": False, "mtime": False, "unknown": False}),
        ("mtime", {"name": False, "mtime": True, "unknown": False}),
        # صفّ رُحّل من قبل أن يُسجَّل المصدر: الصمت كان يُقرأ «سليم»
        (None, {"name": False, "mtime": False, "unknown": True}),
    ],
)
def test_the_panel_says_where_the_date_came_from(
    tmp_path: Path, source: str | None, expected: dict[str, bool]
) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        library.conn.execute(
            "UPDATE items SET date_source = ? WHERE rel_path = ?", (source, rel_path)
        )
        library.conn.commit()
        # ``load`` حُذف (قرار 64): تُقرأ الشاشة من فهرس مفتوح من جديد، كما في إقلاع.
        library.close()
        library = Library(root=tmp_path, scan_now=False)
        app, _ = open_detail(library, rel_path)
        assert date_lines(app) == expected
        # وسبيل التصحيح حاضر في اللوحة، لا سطر تشخيص وحده
        assert any(
            isinstance(control, ft.TextButton) and control.content == "صحّح التاريخ"
            for control in walk(app.root.content)
        )
    finally:
        library.close()


def test_a_date_typed_with_a_time_is_saved_with_its_time(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        app, entry = open_detail(library, rel_path)
        app._date_dialog(entry)
        field = next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.TextField)
        )
        assert field.value == "2026-05-01 10:10", "الحقل لا يبدأ من التاريخ الحالي"
        field.value = "2019-03-04 17:45"
        save = next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.FilledButton)
        )
        save.on_click(None)

        row = library.row(rel_path)
        assert row is not None
        assert row["date"] == "2019-03-04 17:45:00"
        assert row["time_known"] == 1
        assert entry.time_known is True
    finally:
        library.close()


def test_a_date_typed_without_a_time_does_not_claim_midnight(tmp_path: Path) -> None:
    """القاعدة نفسها التي بُني عليها تمييز الصفوف القديمة، عند يد المستخدم."""
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        app, entry = open_detail(library, rel_path)
        app._date_dialog(entry)
        field = next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.TextField)
        )
        field.value = "2019-03-04"
        next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.FilledButton)
        ).on_click(None)

        row = library.row(rel_path)
        assert row is not None
        assert row["date"] == "2019-03-04 00:00:00"
        assert row["time_known"] == 0, "ادّعى معرفة ساعة كتبها أحدهم بلا ساعة"
        assert "·" not in "\n".join(texts(app)), "عُرض وقت لا نعرفه"
    finally:
        library.close()


def test_a_typed_value_that_is_not_a_date_says_so_and_keeps_the_old_one(
    tmp_path: Path,
) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        app, entry = open_detail(library, rel_path)
        before = dict(library.row(rel_path) or {})
        app._date_dialog(entry)
        field = next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.TextField)
        )
        field.value = "أمس"
        next(
            control
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.FilledButton)
        ).on_click(None)

        assert field.error, "لم يُقل للمستخدم ما الشكل المقبول"
        assert dict(library.row(rel_path) or {}) == before, "تغيّر التاريخ برغم الخطأ"
    finally:
        library.close()


def test_the_two_controls_do_not_overwrite_each_other(tmp_path: Path) -> None:
    """تاريخ كتبه صاحب الصورة يبقى، إلا إذا ضغط «اقرأ من اسم الملف» بنفسه."""
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        app, entry = open_detail(library, rel_path)
        library.set_date(entry, datetime(2001, 2, 3, 4, 5), True)

        # إعادة فحص كاملة لا تمسّ ما كتبه بيده
        library.scan()
        row = library.row(rel_path)
        assert row is not None
        assert row["date"] == "2001-02-03 04:05:00"
        # الرسالة هنا كانت تقول «لم يُنسب إلى يده» والشرط يثبّت «name»:
        # تناقضٌ في الاختبار نفسه، والشرط هو الذي كان خطأ.
        # القاعدة: حين يتغيّر سلوك واختبار يعارضه، اقرأ رسالة الاختبار قبل
        # شرطه - اختبار مسمّى للصواب قد يفرض الخطأ، ويبدو تغطيةً وهو ادّعاء.
        assert row["date_source"] == "user", (
            "تاريخ كتبه صاحب الصورة لم يُنسب إلى يده"
        )

        # ولمس الزرّ هو الذي يعيده إلى تاريخ الاسم، ومصدره معه
        library.reread_date(library.entries[rel_path])
        row = library.row(rel_path)
        assert row is not None
        assert row["date"] == "2026-05-01 10:10:10"
        assert row["date_source"] == "name", (
            "تاريخ قُرئ من الاسم نُسب إلى يد صاحبه"
        )
    finally:
        library.close()


def test_reading_from_the_name_is_not_offered_when_the_name_has_no_date(
    tmp_path: Path,
) -> None:
    """``reread_date`` تسقط إلى وقت تعديل الملف، فزرٌّ بلا تاريخ في الاسم
    كان سيستبدل تاريخاً كتبه صاحب الصورة بتاريخ نسخ الملف."""
    library = make_library(tmp_path, name="IMG_0002.jpg")
    try:
        rel_path = library.all_entries()[0].rel_path
        app, entry = open_detail(library, rel_path)
        app._date_dialog(entry)
        buttons = [
            control.content
            for control in walk(app.page.dialogs[-1])
            if isinstance(control, ft.TextButton)
        ]
        assert "اقرأ من اسم الملف" not in buttons
        assert any(
            isinstance(control, ft.Text)
            and "اسم الملف لا يحمل تاريخاً" in str(control.value)
            for control in walk(app.page.dialogs[-1])
        )
    finally:
        library.close()


@pytest.mark.parametrize(
    ("text", "known", "second"),
    [
        ("2019-03-04", False, 0),
        ("2019-03-04 17:45", True, 0),
        ("2019-03-04 17:45:30", True, 30),
        ("  2019-03-04  ", False, 0),
    ],
)
def test_the_typed_form_is_read_as_typed(text: str, known: bool, second: int) -> None:
    parts = parse_date_input(text)
    assert parts is not None
    date, time_known = parts
    assert time_known is known
    assert date.second == second


@pytest.mark.parametrize(
    "text", ["", "أمس", "2019-13-04", "04/03/2019", "2019-03-04 25:00"]
)
def test_what_is_not_a_date_is_refused(text: str) -> None:
    assert parse_date_input(text) is None


def test_the_two_readers_keep_their_own_rules() -> None:
    """قاعدة الاسم لا تتغيّر بقاعدة الحقل: لكل قارئ قواعده واختباره."""
    # اسم ملف: الثواني مطلوبة، والفواصل كما تكتبها الكاميرات
    assert parse_timestamp_parts("2026-05-01_101010") == (
        datetime(2026, 5, 1, 10, 10, 10),
        True,
    )
    assert parse_timestamp_parts("2026-05-01") == (datetime(2026, 5, 1), False)
    # وحقل مكتوب: الدقائق تكفي
    assert parse_date_input("2026-05-01 10:10") == (
        datetime(2026, 5, 1, 10, 10),
        True,
    )
