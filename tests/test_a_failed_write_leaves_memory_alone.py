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

ومسح AST بعد الإصلاح سمّى الشكل نفسه في مواضع أخرى من `core.py`، فقيس كل واحد
بفهرس مشغول (06:08): `set_date` و`add_image` (صفّ موجود) و`_drop_card`
و`_write_card` و`_write_fit_view` و`_drop_fit` كانت كلها تترك الذاكرة على غير
ما في الفهرس، وصار الترتيب فيها جميعاً: الكتابة أولاً. و`ensure_thumbnail` قيس
فسقط قبل أن يمسّ الذاكرة — لا عيب فيه، ولا تغيير.
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime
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


# ---------------------------------------------------------------------------
# الشكل نفسه في مواضع أخرى من core.py: الكتابة أولاً، والذاكرة بعدها
# ---------------------------------------------------------------------------


def column(library: Library, rel_path: str, name: str):
    return library.conn.execute(
        f"SELECT {name} FROM items WHERE rel_path = ?", (rel_path,)
    ).fetchone()[0]


def test_a_date_that_fails_to_save_does_not_move_in_memory(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        before = entry.date
        blocker = block_the_index(library)
        try:
            with pytest.raises(sqlite3.OperationalError):
                library.set_date(entry, datetime(2020, 1, 2, 3, 4, 5))
        finally:
            blocker.rollback()
            blocker.close()
        assert entry.date == before, "الذاكرة أخذت تاريخاً لم يُكتب"
        assert column(library, entry.rel_path, "date").startswith(
            before.strftime("%Y-%m-%d")
        ), column(library, entry.rel_path, "date")
    finally:
        app.thumbs.stop()
        library.close()


def test_a_re_added_photo_keeps_its_name_when_the_write_fails(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        before_name, before_date = entry.name, entry.date
        blocker = block_the_index(library)
        try:
            with pytest.raises(sqlite3.OperationalError):
                library.add_image(
                    entry.path,
                    "اسم-جديد",
                    datetime(2021, 5, 6, 7, 8, 9),
                    date_source="user",
                )
        finally:
            blocker.rollback()
            blocker.close()
        assert (entry.name, entry.date) == (before_name, before_date), (
            "الاسم أو التاريخ تغيّر في الذاكرة رغم أن الكتابة فشلت"
        )
        assert column(library, entry.rel_path, "name") == before_name
    finally:
        app.thumbs.stop()
        library.close()


def test_a_card_that_fails_to_drop_stays_in_memory(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        library.ensure_thumbnail(entry)
        assert entry.card_thumb is not None
        kept = entry.card_thumb
        blocker = block_the_index(library)
        try:
            with pytest.raises(sqlite3.OperationalError):
                library._drop_card(entry)
        finally:
            blocker.rollback()
            blocker.close()
        assert entry.card_thumb == kept, "الذاكرة أسقطت بطاقة ما زال الصفّ يشير إليها"
        assert column(library, entry.rel_path, "card") == library._thumb_rel(kept)
    finally:
        app.thumbs.stop()
        library.close()


def test_a_card_that_fails_to_write_stays_out_of_memory(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        library.ensure_thumbnail(entry)
        before = entry.card_thumb
        from PIL import Image as _Image

        with _Image.open(entry.thumb_path) as thumb:
            # صورة مختلفة عن المصغرة الحالية: بطاقة من البكسلات نفسها تحمل
            # البصمة نفسها، فيمرّ الاختبار حتى بترتيب خاطئ (ضابط لا يسقط).
            picture = thumb.convert("RGB").crop((0, 0, 40, 40)).copy()
        blocker = block_the_index(library)
        try:
            with pytest.raises(sqlite3.OperationalError):
                library._write_card(entry, entry.thumb_path, picture)
        finally:
            blocker.rollback()
            blocker.close()
        assert entry.card_thumb == before, "الذاكرة أخذت بطاقة لم يُكتب مسارها"
        assert column(library, entry.rel_path, "card") == library._thumb_rel(before)
    finally:
        app.thumbs.stop()
        library.close()


def test_a_fit_view_that_fails_to_drop_stays_in_memory(
    tmp_path: Path, monkeypatch
) -> None:
    app, library, entry, said = build(tmp_path)
    try:
        library.ensure_thumbnail(entry)
        blocker = block_the_index(library)
        try:
            with pytest.raises(sqlite3.OperationalError):
                library._drop_fit(entry)
        finally:
            blocker.rollback()
            blocker.close()
        assert column(library, entry.rel_path, "fit") is not None
        assert entry.fit_view is not None, "الذاكرة أسقطت نسخة عرض ما زال الصفّ يشير إليها"
    finally:
        app.thumbs.stop()
        library.close()
