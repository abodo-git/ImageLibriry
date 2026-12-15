"""زر «أعد صناعة المصغرات»: فشل واحد يُقال، والحلقة لها شرط خروج وحدّ.

الحلقة كانت `while True` بلا التقاط: قفل فهرس في أثناء تسجيل فشل يخرج من
الدالة، فلا تُقال الكلمة ولا يُحدَّث العرض. وسؤال «ما يُنهيها» له جواب لا
يُخمَّن: دفعة لا تُنتج مصغرة واحدة - لأن ما فشل فشلاً دائماً خرج من قائمة
العمل بسجلّه، وما تعذّر تعذّراً عابراً لا يُسجَّل ويُعاد في الطابور بمهلته.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def make_app(tmp_path: Path, count: int = 3):
    for index in range(count):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg",
            color=(index * 60 % 255, 20, 30),
        )
    library = Library(root=tmp_path)
    library.scan()
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL")
    library.conn.commit()
    for thumb in library.thumbs_dir.rglob("*"):
        if thumb.is_file():
            thumb.unlink()
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    # العرض والتحديث ليسا موضوع هذا الاختبار: تُثبَّت لتُقاس الحلقة وحدها.
    instance._refresh_list = lambda **_kwargs: None  # type: ignore[method-assign]
    instance._refresh_alerts = lambda: None  # type: ignore[method-assign]
    return instance, page, library


def test_a_failure_inside_the_retry_is_reported_and_does_not_escape(
    tmp_path: Path, monkeypatch
) -> None:
    instance, page, library = make_app(tmp_path)
    hits = {"count": 0}

    def locked(limit=200, include_vanished=False):
        hits["count"] += 1
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(library, "fill_missing_thumbs", locked)
    said: list[str] = []
    instance._error = lambda message: said.append(message)  # type: ignore[method-assign]
    try:
        instance._retry_missing_thumbs(None)
        assert hits["count"] == 1, hits
        assert said and "مشغول" in said[0], said
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_loop_is_bounded_when_every_round_makes_one(
    tmp_path: Path, monkeypatch
) -> None:
    """دورة تنجح فيها صورة تُخرجها من القائمة: الدورات لا تتجاوز الصور الناقصة."""
    instance, _page, library = make_app(tmp_path, count=3)
    hits = {"count": 0}

    def always_one(limit=200, include_vanished=False):
        hits["count"] += 1
        return 1

    monkeypatch.setattr(library, "fill_missing_thumbs", always_one)
    try:
        instance._retry_missing_thumbs(None)
        assert hits["count"] <= 4, hits
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_permanently_unreadable_photo_ends_the_loop(tmp_path: Path) -> None:
    """صورة تالفة دائماً تُسجَّل فشلاً في أول محاولة، فتنتهي الحلقة."""
    instance, _page, library = make_app(tmp_path, count=1)
    entry = library.all_entries()[0]
    # العامل قد يكون بنى مصغرة أثناء إنشاء التطبيق: تُنحّى من الفهرس والقرص
    # معاً حتى يكون العمل المطلوب حقيقياً.
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL")
    library.conn.commit()
    for thumb in library.thumbs_dir.rglob("*"):
        if thumb.is_file():
            thumb.unlink()
    (library.data_dir / entry.rel_path).write_bytes(b"not an image at all")
    try:
        instance._retry_missing_thumbs(None)
        assert len(library.thumb_failure_map()) == 1, library.thumb_failure_map()
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_button_retries_a_photo_that_failed_before(tmp_path: Path) -> None:
    """الوعد في اسم الزر: صورة فشلت أمس وأُصلحت اليوم تُعاد، لا تُتخطّى.

    `next_missing_thumbs` يستثني كل صفّ له سطر في `thumb_failures`، فلو لم
    يمسح الزر السجلّ أولاً لكان يمرّ على الصور التي يضغطه المستخدم من أجلها
    بالضبط. الزر يمسح السجلّ أولاً، وهذا الاختبار يثبت الوعد: فشل، ثم إصلاح،
    ثم نجاح.
    """
    instance, _page, library = make_app(tmp_path, count=1)
    entry = library.all_entries()[0]
    path = library.data_dir / entry.rel_path
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL")
    library.conn.commit()
    for thumb in library.thumbs_dir.rglob("*"):
        if thumb.is_file():
            thumb.unlink()
    try:
        path.write_bytes(b"not an image at all")
        instance._retry_missing_thumbs(None)
        assert len(library.thumb_failure_map()) == 1, library.thumb_failure_map()

        # أُصلحت على القرص منذ أمس
        make_image(path, (120, 40, 200))
        instance._retry_missing_thumbs(None)

        assert len(library.thumb_failure_map()) == 0, "الزر تخطّى صورة فشلت قبل"
        assert library.thumbnail_path_for(entry.rel_path).exists()
    finally:
        instance.thumbs.stop()
        library.close()
