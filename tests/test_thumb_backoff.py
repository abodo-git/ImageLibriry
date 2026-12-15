"""فشل عابر في الفهرس (قفل) لا يُعاد فوراً: مهلة قصيرة، لا دوران على نواة.

قيس قبل الإصلاح: صورة واحدة تُعيد المحاولة 75,793 مرة في 1.5 ثانية، لأن الفشل
العابر كان يُعاد إلى الطابور ويُسحب في الحلقة نفسها. والخيط الواحد هو الذي
يخدم مصغرات المكتبة كلها، فالدوران يُجوّع بقية الصور ويحرق نواة أثناء انتظار
كاتب آخر في الفهرس.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from PIL import Image

from core import Library
from thumbs import ThumbWorker


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), color).save(path)
    return path


def make_library(tmp_path: Path, count: int = 2) -> Library:
    for index in range(count):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg",
            color=(index * 60 % 255, 20, 30),
        )
    library = Library(root=tmp_path)
    library.scan()
    return library


def test_a_locked_index_is_retried_with_a_delay_not_in_a_spin(tmp_path: Path) -> None:
    library = make_library(tmp_path, count=1)
    entry = library.all_entries()[0]
    calls = {"count": 0}
    real = library.ensure_thumbnail

    def locked(item):
        if item.rel_path == entry.rel_path:
            calls["count"] += 1
            raise sqlite3.OperationalError("database is locked")
        return real(item)

    library.ensure_thumbnail = locked  # type: ignore[method-assign]
    worker = ThumbWorker(library)
    try:
        worker.request(entry)
        worker.start()
        time.sleep(1.2)
        worker.stop()
        # دليل أن الحقن وقع: المحاولة جرت.
        assert calls["count"] >= 2, calls
        # وبمهلة: محاولات قليلة في ثانية، لا عشرات الآلاف.
        assert calls["count"] < 15, f"دوران: {calls['count']} محاولة في 1.2 ثانية"
        # ولم يُسجَّل فشلاً دائماً: الفهرس مشغول، لا الصورة تالفة.
        assert len(library.thumb_failure_map()) == 0
    finally:
        worker.stop()
        library.close()


def test_the_retry_table_is_the_process_and_the_delay_is_short(
    tmp_path: Path,
) -> None:
    """جدول الإعادة في الذاكرة وحدها، ومهلته جزء من ثانية لا ثوانٍ.

    الأمران مقصودان لا عارضان، ويُكتبان هنا لأن توحيد سياسة الإعادة قد يغيّرهما
    بلا أن يسقط اختبار: المهلة الطويلة تُبقي صورة بلا مصغرة ثانية كاملة لكل
    محاولة على مكتبة فيها آلاف؛ والجدول غير المحفوظ يعني أن إعادة تشغيل تُنسى
    الإعادة - والصورة لا تضيع: لم تُسجَّل فشلاً، فالفحص التالي يعيدها.
    """
    library = make_library(tmp_path, count=1)
    entry = library.all_entries()[0]
    worker = ThumbWorker(library)
    try:
        assert 0 < worker.retry_delay <= 1.0, (
            f"مهلة إعادة {worker.retry_delay} ثانية: تأخير لا مهلة"
        )
        worker._report_failure(entry.rel_path, "database is locked")
        assert entry.rel_path in worker._retry, "لم تُجدول إعادة"
        due = worker._retry[entry.rel_path]
        wait = due - time.monotonic()
        assert 0 < wait <= worker.retry_delay, f"إعادة بعد {wait:.2f} ثانية"

        # عامل جديد على المكتبة نفسها لا يعرف الإعادة المنتظرة: الجدول في
        # الذاكرة، لا في الفهرس - والصورة ليست فاشلة، فالفحص التالي يعيدها.
        fresh = ThumbWorker(library)
        try:
            assert fresh._retry == {}
            assert len(library.thumb_failure_map()) == 0, "قفل مؤقت سُجّل فشلاً دائماً"
        finally:
            fresh.stop()
    finally:
        worker.stop()
        library.close()


def test_the_retry_lands_once_the_index_is_free_again(tmp_path: Path) -> None:
    """المهلة لا تُلغي الإعادة: بعد أن يهدأ الفهرس تُصنع المصغرة."""
    library = make_library(tmp_path, count=1)
    entry = library.all_entries()[0]
    state = {"locked": True}
    real = library.ensure_thumbnail

    def flaky(item):
        if state["locked"]:
            raise sqlite3.OperationalError("database is locked")
        return real(item)

    library.ensure_thumbnail = flaky  # type: ignore[method-assign]
    worker = ThumbWorker(library)
    try:
        worker.request(entry)
        worker.start()
        time.sleep(0.2)
        state["locked"] = False
        deadline = time.time() + 5
        while time.time() < deadline:
            if library.thumbnail_path_for(entry.rel_path).exists():
                break
            time.sleep(0.05)
        assert library.thumbnail_path_for(entry.rel_path).exists(), "لم تُصنع بعد زوال القفل"
        assert len(library.thumb_failure_map()) == 0
    finally:
        worker.stop()
        library.close()


def test_other_photos_are_served_while_one_waits_for_its_retry(tmp_path: Path) -> None:
    """صورة في مهلة إعادة لا تحجب بقية المكتبة."""
    library = make_library(tmp_path, count=3)
    entries = {entry.rel_path: entry for entry in library.all_entries()}
    stuck = sorted(entries)[0]
    real = library.ensure_thumbnail

    def locked(item):
        if item.rel_path == stuck:
            raise sqlite3.OperationalError("database is locked")
        return real(item)

    library.ensure_thumbnail = locked  # type: ignore[method-assign]
    worker = ThumbWorker(library)
    try:
        worker.start()
        deadline = time.time() + 8
        made = []
        while time.time() < deadline:
            made = [
                rel
                for rel in entries
                if rel != stuck and library.thumbnail_path_for(rel).exists()
            ]
            if len(made) == 2:
                break
            time.sleep(0.05)
        assert len(made) == 2, f"حُجبت المكتبة: {made}"
        assert not library.thumbnail_path_for(stuck).exists()
    finally:
        worker.stop()
        library.close()
