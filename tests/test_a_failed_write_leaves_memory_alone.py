"""كتابة تفشل لا تترك أثراً في الذاكرة: الاتجاه والزاوية لا يُحفظان مرّتين.

قيس (05:44) بالضغط على «تدوير يمين» في شاشة القص والفهرس مشغول بمتصّل آخر:
البرنامج قال «تعذر تدوير الصورة … فهرس المكتبة مشغول»، وقالها وهو قد غيّر
`entry.rotate` في الذاكرة إلى 1 والفهرس ما زال 0. ثم ضغطت «حفظ المصغرة» بعد
أن تحرّر الفهرس: كُتبت المصغرة **300×400** عمودية والصورة على الشاشة **400×300**
أفقية — أي أن الاتجاه الذي قيل إنه فشل نُفّذ في المصغرة، وصار للصورة اتجاهان.

السبب: `entry.rotate` و`entry.angle` كانا يُكتبان قبل `_touch`، و`_touch` هي
التي ترفع حين يكون الفهرس مشغولاً. فصار الترتيب: الفهرس أولاً، والذاكرة بعده.

والاختبار يقيس العاقبة المرئية لا الترتيب وحده: أبعاد المصغرة التي ستُعرض،
وقيمة الاتجاه في الفهرس، بعد محاولة فاشلة ثم حفظ ناجح.
"""

from __future__ import annotations

import asyncio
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
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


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


def _press(root, text: str) -> None:
    button = next(
        control
        for control in _walk(root)
        if getattr(control, "on_click", None) and _label(control) == text
    )
    result = button.on_click(None)
    if asyncio.iscoroutine(result):
        asyncio.run(result)


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), (40, 90, 160)).save(folder / "p.jpg", quality=92)
    library = Library(root=tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    said: list[str] = []
    app._toast = lambda text, error=False: said.append(text)
    app._error = lambda text: said.append(text)
    entry = next(iter(library.entries.values()))
    return app, library, entry, said


def block_the_index(library: Library):
    # مهلة قصيرة على المتصّل الذي سيصطدم بالقفل: الانتظار الطويل يجعل الاختبار
    # بطيئاً بلا أن يقيس شيئاً أكثر.
    library.conn.execute("PRAGMA busy_timeout = 200")
    blocker = sqlite3.connect(library.root / "library.db", timeout=1, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    blocker.execute("UPDATE items SET name = name")
    return blocker


def stored(library: Library, column: str):
    return library.conn.execute(f"SELECT {column} FROM items").fetchone()[0]


def test_a_rotate_that_fails_leaves_the_picture_upright(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        app.show_crop(entry, return_to_detail=True)
        blocker = block_the_index(library)
        try:
            _press(app.root, "تدوير يمين")
        finally:
            blocker.rollback()
            blocker.close()
        assert said and "مشغول" in said[0], said
        assert entry.rotate == 0, "الذاكرة أخذت الاتجاه الذي قيل إنه فشل"
        assert stored(library, "rotate") == 0, "الفهرس تغيّر رغم رسالة الفشل"

        said.clear()
        _press(app.root, "حفظ المصغرة")
        assert said and "تم حفظ" in said[0], said
        assert stored(library, "rotate") == 0, "الحفظ اللاحق كتب الاتجاه الفاشل"
        with Image.open(entry.thumb_path) as thumb:
            assert thumb.size == (400, 300), (
                f"المصغرة {thumb.size} ولا تطابق الصورة التي كانت على الشاشة (400, 300)"
            )
    finally:
        app.thumbs.stop()
        library.close()


def test_a_straighten_that_fails_leaves_the_angle_alone(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        library.set_angle(entry, 4.0)
        app.show_crop(entry, return_to_detail=True)
        blocker = block_the_index(library)
        try:
            _press(app.root, "تصفير")
        finally:
            blocker.rollback()
            blocker.close()
        assert said and "مشغول" in said[0], said
        assert entry.angle == 4.0, "الذاكرة صُفّرت رغم أن الفهرس لم يُكتب"
        assert stored(library, "angle") == 4.0, "الفهرس صُفّر رغم رسالة الفشل"
    finally:
        app.thumbs.stop()
        library.close()
