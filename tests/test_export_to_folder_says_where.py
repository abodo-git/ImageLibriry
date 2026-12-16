"""«صدّر إلى هذا المجلد» يقول أين هبط الملف، بعد أن يُغلق الحوار.

قيس (05:19) بالضغط على الزرّين في شاشة التفاصيل: الملف يهبط في المجلد المكتوب
(`p-edited.jpg`)، والحوار يُغلق، و**صفر رسائل** بعد الإغلاق. الرسالة كانت
تُبنى في `_export` ثم تُرمى حين يكون `in_place` سطرَ الحوار: تُقال فقط حين
يكون المستدعي بلا حوار. فمن كتب مساراً بيده لا يقرأ أنه نجح ولا أين، ويبحث
في كل مجلد عن ملف يظنّ أنه لم يُصدَّر.

الحارسان يقيسان الرسالة على ما هبط فعلاً: اسم الملف يُقرأ من القرص لا من نصّ
مكتوب هنا، والرسالة تُقرأ من الرسالة نفسها لا من الشيفرة. والثالث يقيس
الترتيب: الرسالة تُقال بعد إغلاق الحوار، لا قبله.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


def _walk(control):
    found = []
    stack = [control]
    while stack:
        item = stack.pop()
        found.append(item)
        for attr in ("controls", "content", "actions"):
            child = getattr(item, attr, None)
            if isinstance(child, list):
                stack.extend(c for c in child if isinstance(c, ft.Control))
            elif isinstance(child, ft.Control):
                stack.append(child)
    return found


def _label(button) -> str:
    content = getattr(button, "content", None)
    if isinstance(content, str):
        return content
    for control in _walk(button):
        value = getattr(control, "value", None)
        if isinstance(value, str) and value:
            return value
    return ""


def _press(control) -> None:
    handler = getattr(control, "on_click", None)
    assert handler is not None, f"الزرّ {_label(control)!r} بلا معالج"
    result = handler(None)
    if asyncio.iscoroutine(result):
        asyncio.run(result)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), (40, 90, 160)).save(folder / "p.jpg", quality=92)
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    target = tmp_path.parent / (tmp_path.name + "-out")
    target.mkdir()
    return app, library, page, target


def export_through_the_dialog(app, page, target: Path) -> None:
    """يضغط «تصدير إلى مجلد» ثم يكتب المسار ثم يضغط «صدّر إلى هذا المجلد»."""
    entry = next(iter(app.library.entries.values()))
    app.show_detail(entry)
    opener = next(
        control
        for control in _walk(app.root)
        if getattr(control, "on_click", None) and _label(control) == "تصدير إلى مجلد"
    )
    _press(opener)
    dialogs = [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]
    assert dialogs, "لم يُفتح حوار المسار"
    dialog = dialogs[-1]
    field = next(c for c in _walk(dialog) if isinstance(c, ft.TextField))
    field.value = str(target)
    sender = next(
        control
        for control in _walk(dialog)
        if getattr(control, "on_click", None)
        and _label(control) == "صدّر إلى هذا المجلد"
    )
    _press(sender)


def written_by_this_press(target: Path, before: set[Path]) -> Path:
    added = {path for path in target.rglob("*") if path.is_file()} - before
    assert len(added) == 1, f"كُتب {len(added)} ملفاً لا واحداً: {sorted(map(str, added))}"
    return next(iter(added))


def test_the_press_says_the_folder_and_the_name_that_landed(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, page, target = build(tmp_path)
    said: list[str] = []
    try:
        monkeypatch.setattr(app, "_toast", lambda text, error=False: said.append(text))
        monkeypatch.setattr(app, "_error", lambda text: said.append(text))
        before = {path for path in target.rglob("*") if path.is_file()}
        export_through_the_dialog(app, page, target)
        landed = written_by_this_press(target, before)
        assert said, "نجح التصدير ولم يُقل شيء: لا يعرف صاحبه أين هبط الملف"
        assert len(said) == 1, said
        assert str(target) in said[0], said[0]
        assert landed.name in said[0], (landed.name, said[0])
    finally:
        app.thumbs.stop()
        library.close()


def test_the_second_export_names_the_second_file(
    tmp_path: Path, monkeypatch
) -> None:
    """اسم الملف في الرسالة يُقرأ من القرص: التصدير الثاني يكتب اسماً آخر."""
    app, library, page, target = build(tmp_path)
    said: list[str] = []
    try:
        monkeypatch.setattr(app, "_toast", lambda text, error=False: said.append(text))
        monkeypatch.setattr(app, "_error", lambda text: said.append(text))
        before = {path for path in target.rglob("*") if path.is_file()}
        export_through_the_dialog(app, page, target)
        first = written_by_this_press(target, before)
        before = {path for path in target.rglob("*") if path.is_file()}
        export_through_the_dialog(app, page, target)
        second = written_by_this_press(target, before)
        assert first != second, "التصدير الثاني كتب فوق الأول"
        assert len(said) == 2, said
        assert second.name in said[1], (second.name, said[1])
        assert second.name != first.name, (first.name, second.name)
    finally:
        app.thumbs.stop()
        library.close()


def test_the_message_comes_after_the_dialog_is_gone(
    tmp_path: Path, monkeypatch
) -> None:
    """الرسالة تُقال بعد الإغلاق: ما يُقال قبله يُمحى معه (RULE 4)."""
    app, library, page, target = build(tmp_path)
    seen: list[tuple[str, int]] = []
    try:
        def record(text: str, error: bool = False) -> None:
            open_dialogs = len([d for d in page.dialogs if isinstance(d, ft.AlertDialog)])
            seen.append((text, open_dialogs))

        monkeypatch.setattr(app, "_toast", record)
        monkeypatch.setattr(app, "_error", lambda text: seen.append((text, -1)))
        export_through_the_dialog(app, page, target)
        assert seen, "لم تُقل كلمة"
        assert seen[0][1] == 0, f"قيلت الرسالة وحوار المسار ما زال مفتوحاً: {seen[0]}"
    finally:
        app.thumbs.stop()
        library.close()
