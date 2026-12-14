"""مخزن «بلا مصغرة»: مفتاحه نسخة الكتابة، والحقيقة تُستعاد عند التفعيل.

الرسم عند كل ضغطة بطاقة يبني الشريحة، وقياسها على القرص 27.1 مللي على ويندوز
لـ3,000 صفّ (نحو 217 لـ24,000). فالمخزن يخدم الرقم المعروف، والقياس يقع عند
تفعيل الشريحة.

وثلاثة شروط محروسة، وتمييز واحد:
- رسم بلا تغيير لا يستعلم.
- كل نوع كتابة يُبطل المخزن - ويُقاس الإبطال بالاستعلامات لا بالقيمة، لأن
  تصحيح تاريخ قد يُبطل المخزن ويُنتج القائمة نفسها.
- والاتجاه المعاكس: القيمة تتغيّر فعلاً بعد تغيير يغيّرها (كتابة مصغرة).
- والحذف من خارج التطبيق (بلا كتابة) يُرى عند التفعيل لا في الرسم.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image
from test_rotate_batch import FakePage

import core
from core import Library


def make_library(root: Path, count: int = 4) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (60, 40), (10, 20, 30)).save(folder / f"IMG_000{index}.jpg")
    library = Library(root=root)
    library.scan()
    library.thumbs_dir.mkdir(parents=True, exist_ok=True)
    return library


def give_thumb(library: Library, rel_path: str) -> None:
    thumb = library.thumbs_dir / core.thumb_file_name(rel_path)
    thumb.write_bytes(b"x")
    library.conn.execute(
        "UPDATE items SET thumb = ? WHERE rel_path = ?",
        (library._thumb_rel(thumb), rel_path),
    )
    library.conn.commit()


def count_statements(library: Library, call) -> int:
    seen: list[str] = []
    library.conn.set_trace_callback(seen.append)
    try:
        call()
    finally:
        library.conn.set_trace_callback(None)
    return len(seen)


def test_a_second_repaint_costs_no_query(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    try:
        library.paths_without_thumbnail()
        queries = count_statements(library, library.paths_without_thumbnail)
        assert queries == 0, f"رسم بلا تغيير نفّذ {queries} استعلاماً"
    finally:
        library.close()


@pytest.mark.parametrize("change", ["date", "thumb", "delete"])
def test_each_kind_of_change_invalidates(tmp_path: Path, change: str) -> None:
    library = make_library(tmp_path)
    try:
        before = library.paths_without_thumbnail()
        assert len(before) == 4, before

        if change == "date":
            library.set_date(library.entries["d/IMG_0000.jpg"], datetime(2015, 1, 1), True)
        elif change == "thumb":
            give_thumb(library, "d/IMG_0000.jpg")
        else:
            library.conn.execute("DELETE FROM items WHERE rel_path = ?", ("d/IMG_0000.jpg",))
            library.conn.commit()

        queries = count_statements(library, library.paths_without_thumbnail)
        assert queries > 0, f"تغيير «{change}» لم يُبطل المخزن"
        after = library.paths_without_thumbnail()
        if change == "date":
            # تصحيح تاريخ لا يعطي مصغرة: القيمة نفسها، والمهم أن المخزن أُبطل
            assert "d/IMG_0000.jpg" in after, after
        else:
            assert after != before, f"تغيير «{change}» لم يغيّر النتيجة: {before}"
            assert "d/IMG_0000.jpg" not in after, after
    finally:
        library.close()


def test_a_deletion_from_outside_is_seen_when_the_disk_is_verified(
    tmp_path: Path,
) -> None:
    """حذف ملف مصغرة من خارج التطبيق: الرسم يخدم المعروف، والتفعيل يقيس."""
    library = make_library(tmp_path)
    try:
        give_thumb(library, "d/IMG_0000.jpg")
        assert "d/IMG_0000.jpg" not in library.paths_without_thumbnail()
        thumb = library.thumbs_dir / core.thumb_file_name("d/IMG_0000.jpg")
        thumb.unlink()  # بلا كتابة على الفهرس

        assert "d/IMG_0000.jpg" not in library.paths_without_thumbnail(), (
            "المخزن يجب أن يخدم آخر رقم معروف في الرسم"
        )
        assert "d/IMG_0000.jpg" in library.paths_without_thumbnail(verify_disk=True), (
            "التحقق عند التفعيل لم يُعِد القياس على القرص"
        )
    finally:
        library.close()


class SlowPage(FakePage):
    """صفحة تُشغّل العمل على خيط ولا تنتظره: بها يُقاس أن الرسم لا يتوقف."""

    def __init__(self, release) -> None:
        import threading

        super().__init__()
        self.threads: list[str] = []
        self._release = release
        self._threading = threading

    def run_thread(self, handler, *args, **kwargs):
        def run() -> None:
            self._release.wait(5)
            handler(*args, **kwargs)

        thread = self._threading.Thread(target=run, daemon=True)
        thread.start()
        self.threads.append(thread.name)


def test_the_label_does_not_wait_for_the_count(tmp_path: Path) -> None:
    """الرسم يرجع قبل أن ينتهي الحساب، ويعرض «…» حتى يصل العدد.

    بلا هذا الاختبار يمرّ كل شيء ويبقى التجميد: نقل الحساب إلى خيط لا يعني
    شيئاً إن كان الرسم ينتظره.
    """
    import threading
    import time

    import main as app_module

    release = threading.Event()
    library = make_library(tmp_path)
    try:
        page = SlowPage(release)
        app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
        app.thumbs.stop()

        started = time.perf_counter()
        app._start_missing_thumbs_count()
        label = app._no_thumb_label()
        elapsed = time.perf_counter() - started
        assert elapsed < 0.2, f"الرسم انتظر الحساب {elapsed * 1000:.0f} مللي"
        assert label == "بلا مصغرة (…)", label
        assert page.threads, "الحساب لم يُرسل إلى خيط"

        release.set()
        deadline = time.perf_counter() + 5
        while app._missing_busy and time.perf_counter() < deadline:
            time.sleep(0.01)
        # العدد المتوقع من المكتبة نفسها، لا رقم مكتوب في الاختبار: العامل
        # الخلفي قد يكون صنع بعض المصغرات قبل أن يُوقف
        expected = len(library.paths_without_thumbnail(verify_disk=True))
        assert app._no_thumb_label() == f"بلا مصغرة ({core.photo_count(expected)})", (
            app._no_thumb_label()
        )
    finally:
        library.close()


def test_a_write_makes_the_label_follow_after_one_repaint(tmp_path: Path) -> None:
    """كتابة في الفهرس: الشريحة تتبع بعد رسم واحد، لا بعد تفعيل يدوي.

    بلا هذا: عامل المصغرات يكتب في الفهرس، والعدد المخزَّن يبقى كما كان،
    فتقول الشريحة رقماً عن حال لم تبقَ حتى يُفعّل الفلتر.
    """
    from test_rotate_batch import FakePage

    import main as app_module

    library = make_library(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        # صورتان بلا مصغرة في الفهرس، فيبدأ العدد من رقم غير صفر
        for rel in ("d/IMG_0000.jpg", "d/IMG_0001.jpg"):
            library.conn.execute(
                "UPDATE items SET thumb = NULL WHERE rel_path = ?", (rel,)
            )
        library.conn.commit()
        app._start_missing_thumbs_count()
        before = app._missing_count
        assert before and before > 0, f"لا صور ناقصة في هذا الترتيب: {before}"

        # كتابة في الفهرس: صورة تخرج من المكتبة (حذف صفّ)
        library.conn.execute("DELETE FROM items WHERE rel_path = ?", ("d/IMG_0000.jpg",))
        library.conn.commit()
        app._refresh_list(update=False)

        assert app._missing_count == before - 1, (
            f"العدد لم يتبع الكتابة: {before} -> {app._missing_count}"
        )
    finally:
        library.close()


def test_the_open_filter_follows_the_count(tmp_path: Path) -> None:
    """والفلتر مفتوح: القائمة تتبع العدد، لا العدد وحده.

    بعد أن يكتب عامل المصغرات، العدد يصحّ في الشريحة - والقائمة كانت تبقى
    كما هي، فتعرض صورة صار لها مصغرة حتى الرسم التالي.
    """
    from test_rotate_batch import FakePage

    import main as app_module

    library = make_library(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        app.no_thumb_only = True
        gone = "d/IMG_0000.jpg"
        library.conn.execute("UPDATE items SET thumb = NULL WHERE rel_path = ?", (gone,))
        library.conn.commit()
        app._start_missing_thumbs_count()
        app._refresh_list(update=False)
        shown_before = len(app._no_thumb_paths())
        assert shown_before >= 1, shown_before

        # المصغرة صُنعت (كتابة في الفهرس)، ثم حساب جديد
        give_thumb(library, gone)
        app._start_missing_thumbs_count()

        assert gone not in app._no_thumb_paths(), "الفلتر ما زال يعرض صورة لها مصغرة"
    finally:
        library.close()
