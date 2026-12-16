"""الشاشة الرئيسية على مكتبة 2000 صورة تُفتح في أجزاء من الثانية.

قيس (09:57) على 2000 صورة: فتح الفهرس 1 مللي، وأول رسم للشاشة 19 مللي،
وإعادة رسمها 18 مللي، وفحص السلامة 40 مللي. هذه هي الحالة التي يلقاها صاحب
المكتبة في أول تشغيل بعد التحديث، فتُثبَّت بميزانية.

والميزانيات سخية عمداً (خمسون ضعف المقيس أو أكثر): اختبار توقيت على الحافة
يفشل على جهاز مشغول لا على كود سيّئ، وأول مرة يفشل كذبة يُشطب الحارس كله.
فهو يصطاد ما يُرى بالعين: رسم صار ثانية بدل عشرين مللي، أو فحص صار يقرأ
القرص كله. ورسالة الفشل تطبع المقيس.
"""

from __future__ import annotations

import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library

PHOTOS = 2000


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path) -> None:
    for index in range(PHOTOS):
        path = (
            tmp_path
            / "Data"
            / f"c{index % 20}"
            / f"2026-09-{index % 28 + 1:02d}_{index:06d}.jpg"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 90), (index % 255, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(500):
        pass
    # كما في مكتبة جاءت من نسخة سابقة: المصغرات موجودة وبصمة القياس غائبة
    library.conn.execute("UPDATE items SET thumb_stamp = NULL")
    library.conn.commit()
    library.close()


def test_opening_the_library_screen_at_two_thousand_photos(
    tmp_path: Path,
) -> None:
    # بناء المكتبة نفسها ليس ضمن الميزانية: هو عُدّة الاختبار لا زمن البرنامج.
    build(tmp_path)
    started = time.monotonic()
    library = Library(root=tmp_path, scan_now=False)
    opened = time.monotonic() - started

    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        started = time.monotonic()
        app.show_library()
        first = time.monotonic() - started
        started = time.monotonic()
        app.show_library()
        second = time.monotonic() - started
        started = time.monotonic()
        report = library.integrity_report()
        checked = time.monotonic() - started

        measured = (
            f"فتح الفهرس {opened*1000:.0f} مللي، أول رسم {first*1000:.0f} مللي،"
            f" إعادة رسم {second*1000:.0f} مللي، فحص {checked*1000:.0f} مللي"
        )
        assert opened < 2.0, measured
        assert first < 1.5, measured
        assert second < 1.5, measured
        assert checked < 2.0, measured
        assert len(report.unmeasured) == PHOTOS, (
            f"{len(report.unmeasured)} «لم تُقس» من {PHOTOS}: المكتبة ليست بحال نسخة سابقة"
        )
    finally:
        library.close()
