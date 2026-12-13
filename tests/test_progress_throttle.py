"""حوار التقدّم يقرأ الحاضر: تحديث واحد كل فاصل، والصورة الأخيرة دائماً.

بلا الفاصل يدفع كل ملف تحديثاً كاملاً إلى حلقة الأحداث، فتتكدّس ألفا تحديث
بعد انتهاء الفحص: الشاشة تقول ٦٥٩ من ٢٠٠٠ عن عملٍ انتهى منذ ثوانٍ، وزرّ
الإيقاف لا يوقف شيئاً لأن ما يراه المستخدم قد وقع. هذه الاختبارات تثبّت
الفاصل، وترسم الصورة الأخيرة، فما يُعرض هو الحاضر لا أرشيفه.
"""

from __future__ import annotations

import time
from pathlib import Path

from test_ui_flows import FakePage

import main as app_module
from core import Library
from ui import base as base_module


def build(tmp_path: Path):
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    bar, count, name, _stop = instance.progress_dialog("تحديث المكتبة", 2000)
    draws: list[str] = []
    page.update = lambda: draws.append(count.value)
    report = instance.progress_reporter(bar, count, name)
    return instance, library, report, draws, count


def test_two_thousand_files_do_not_queue_two_thousand_draws(tmp_path: Path) -> None:
    instance, library, report, draws, count = build(tmp_path)
    try:
        for done in range(1, 2001):
            report(done, 2000, f"img{done:04d}.jpg")
        assert len(draws) <= 5, f"رُسم {len(draws)} تحديثاً لـ 2000 ملف"
        assert "2000 من 2000" in count.value, count.value
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_last_count_is_drawn_even_inside_the_interval(tmp_path: Path) -> None:
    instance, library, report, draws, count = build(tmp_path)
    try:
        report(1, 2000, "a.jpg")
        report(2000, 2000, "z.jpg")
        assert len(draws) == 2, draws
        assert "2000 من 2000" in count.value, count.value
    finally:
        instance.thumbs.stop()
        library.close()


def test_two_reports_inside_one_interval_draw_once(tmp_path: Path) -> None:
    instance, library, report, draws, count = build(tmp_path)
    try:
        report(10, 100, "a.jpg")
        report(20, 100, "b.jpg")
        assert len(draws) == 1, draws
        assert "10 من 100" in count.value, count.value
        time.sleep(base_module.PROGRESS_INTERVAL_MS / 1000 + 0.02)
        report(30, 100, "c.jpg")
        assert len(draws) == 2, draws
        assert "30 من 100" in count.value, count.value
    finally:
        instance.thumbs.stop()
        library.close()
