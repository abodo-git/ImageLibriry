"""الجملة الواحدة التي تقرر كل إعادة في التطبيق، مثبّتة بالاسم.

``is_transient_index_error`` هي الشرط الذي يمرّ منه كل قفل عابر: العامل يعيد
الصورة به بدل أن يسجّلها فاشلة، وحساب البصمات يترك الصفّ بلا بصمة بدل أن
يسجّل فشلاً دائماً يعطّل إعادة المحاولة. وكانت قبل هذا الملف مثبّتة بشيء غير
اسمها: ``test_thumb_backoff`` يقيس أن الصورة تُعاد بعد قفل، و``_report_failure``
يُنادى في اختبار واحد بجملة «database is locked» مكتوبة بيد. فتغيير في
محتوى الشرط - حذف «database table is locked» مثلاً - كان يمرّ بلا أن يسقط
اختبار واحد، لأن كل ما يُجرَّب هو الصيغة التي بقيت.

وهذا ليس تحضيراً لتوحيد سياسة الإعادة: هو ثغرة تُسدّ بذاتها. الشرط الذي يقرر
كل إعادة في التطبيق لا يجوز أن يكون غير مقيس.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from PIL import Image

import core
from core import Library, failure_record, is_transient_index_error

TRANSIENT = [
    "database is locked",
    "database table is locked",
    "Database is locked",
    # الشكل الذي يصل فعلاً: النوع مكتوب قبل النصّ (failure_record)
    "OperationalError: database is locked",
    "OperationalError: database table is locked",
    # نصّ SQLite الكامل حين يذكر اسم الجدول
    "database table is locked: items",
]

NOT_TRANSIENT = [
    # عطل حقيقي: يُسجَّل، ولا يُعاد في الدوران
    "database or disk is full",
    "database disk image is malformed",
    "file is not a database",
    "no such table: items",
    "unable to open database file",
    "attempt to write a readonly database",
    # كلمة «locked» وحدها ليست قفلاً في الفهرس
    "locked",
    "the file is locked by another program",
    "",
]


@pytest.mark.parametrize("message", TRANSIENT)
def test_a_transient_lock_is_recognised(message: str) -> None:
    assert is_transient_index_error(message), (
        f"قفل عابر لا يُعرف، فتُسجَّل صورة سليمة «تعذّرت» أبداً: {message!r}"
    )


@pytest.mark.parametrize("message", NOT_TRANSIENT)
def test_everything_else_is_not_transient(message: str) -> None:
    """لو صار أي من هذه «عابراً» لدار العامل على عطل دائم بلا نهاية."""
    assert not is_transient_index_error(message), (
        f"عطل دائم يُعدّ قفلاً عابراً فيُعاد بلا نهاية: {message!r}"
    )


def test_the_predicate_reads_what_failure_record_writes() -> None:
    """الشكل الذي يُمرَّر فعلاً هو ناتج ``failure_record``، لا نصّ الاستثناء وحده."""
    locked = failure_record(sqlite3.OperationalError("database is locked"))
    full = failure_record(sqlite3.OperationalError("database or disk is full"))
    assert is_transient_index_error(locked)
    assert not is_transient_index_error(full)


def make_library(root: Path) -> Library:
    data = root / "Data" / "d"
    data.mkdir(parents=True)
    Image.new("RGB", (120, 90), (30, 90, 160)).save(data / "2026-01-01_030405.jpg")
    return Library(root=root)


def test_a_permanent_failure_is_recorded_not_retried(tmp_path: Path) -> None:
    """النصف الآخر من الشرط عند موضع النداء: ما ليس قفلاً يُسجَّل ولا يُعاد.

    بدونه يصحّ أن يمرّ الاختبار الآخر لو صار الشرط يقبل كل شيء: كل صورة
    تُعاد، ولا واحدة تُسجَّل، ولا شيء يقول إن الصورة فاشلة.
    """
    from test_rotate_batch import FakePage

    import main as app_module

    library = make_library(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        rel_path = library.all_entries()[0].rel_path
        retried = app.thumbs._report_failure(rel_path, "database or disk is full")
        assert retried is False, "عطل دائم أُعيد كما لو كان قفلاً"
        assert rel_path not in app.thumbs._queued
        recorded = library.thumb_failure_map()
        assert rel_path in recorded, "لم يُسجَّل العطل، فالشاشة لا تقول شيئاً"
        assert "full" in recorded[rel_path]
    finally:
        app.thumbs.stop()
        library.close()


@pytest.mark.parametrize("message", TRANSIENT + NOT_TRANSIENT)
def test_the_retry_object_decides_exactly_as_the_predicate(message: str) -> None:
    """``TransientRetry`` لا يحكم بحكم ثانٍ: قراره هو قرار الشرط، حرفاً بحرف.

    كان هذا الاختبار يقيس الهوية (``thumbs.is_transient_index_error is
    core.is_transient_index_error``) قبل أن يمرّ العامل بالكائن. والهوية لم
    تعد قائمة لأن الطريق صار واحداً عبر ``TransientRetry``، والحكم نفسه لم
    يتغيّر - وهذا يقيس الحكم على كل جملة من الجدولين، لا وجود الاسم.
    """
    assert core.TransientRetry().accepts(message) == is_transient_index_error(message)
