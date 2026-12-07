"""نتيجة البحث تصل إلى الواجهة عبر حلقتها، لا من خيط المؤقّت.

كان `_apply_search` يبني القائمة من خيط `threading.Timer` مباشرةً. التعديل يصل
إذن من خيط ليس الخيط الذي يرسم، فيُسقطه العميل («dropped a patch») ويبقى ما
على الشاشة لا يطابق ما في التطبيق، بلا رسالة. التطبيق يملك الباب الصحيح
(`on_ui_thread` في ui/base.py) ويستخدمه في الفحص الأول؛ البحث لم يكن يستخدمه.
"""

from __future__ import annotations

import threading
from pathlib import Path

from PIL import Image
from test_ui_flows import FakePage, _all_texts

from core import Library
from main import ImageLibraryApp


def make_image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), (30, 60, 90)).save(path, "JPEG", quality=85)
    return path


class RecordingLoop:
    """حلقة تسجّل ما يُطلب تنفيذه عليها، ولا تنفّذه في خيط الطالب."""

    def __init__(self) -> None:
        self.queued: list = []

    def is_running(self) -> bool:
        return True

    def call_soon_threadsafe(self, callback) -> None:
        self.queued.append(callback)


def test_the_search_refresh_reaches_the_ui_through_the_loop(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    page.loop = RecordingLoop()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        # نراقب العمل نفسه: من ينفّذ بناء القائمة، لا مجرد استدعاء page.update
        calls: list[str] = []
        instance._refresh_list = lambda update=True, keep_position=True: calls.append(
            threading.current_thread().name
        )

        worker = threading.Thread(target=instance._apply_search, name="search-timer")
        worker.start()
        worker.join()

        assert not calls, f"بُني التحديث على خيط المؤقّت: {calls}"
        assert page.loop.queued, "تحديث البحث لم يمرّ بحلقة الواجهة"

        # ثم تنفّذ الحلقة ما طُلب عليها، كما تفعل الحلقة الحقيقية
        for callback in page.loop.queued:
            callback()
        assert calls, "لم يُبنَ التحديث بعد تنفيذ الحلقة"
        assert all(name != "search-timer" for name in calls), calls
    finally:
        instance.thumbs.stop()
        library.close()


def test_an_empty_library_being_scanned_says_so(tmp_path: Path) -> None:
    """فهرس فارغ والفحص جارٍ: «لا توجد صور بعد» كذب يدفع المستخدم للإضافة."""
    (tmp_path / "Data").mkdir()
    library = Library(root=tmp_path, scan_now=False)
    page = FakePage()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.scanning = True
        instance.show_library()
        said = " ".join(_all_texts(instance.root.content))
        assert "جاري فحص المجلد" in said
        assert "لا توجد صور بعد" not in said

        instance.scanning = False
        instance.show_library()
        said = " ".join(_all_texts(instance.root.content))
        assert "لا توجد صور بعد" in said
    finally:
        instance.thumbs.stop()
        library.close()
