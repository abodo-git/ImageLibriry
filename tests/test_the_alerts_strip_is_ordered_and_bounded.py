"""شريط التحذيرات: الأشدّ أولاً، وبحدّ ارتفاع لا ينمو بعده.

الترتيب ليس ذوقاً: ما يمسّ ملفاته أو يمنع عملاً يُقرأ أولاً (مجلد البيانات،
ملفات مفقودة، فحص تعذّر، ما جرى لملفاته)، وما يمسّ عرضاً بعده (المصغرات،
حساب الألوان). والأحداث لا تُرفع فوق الأشدّ لأنها أحدث.

والحدّ: ثلث النافذة سقفاً، وما زاد يُمرَّر داخل الشريط. شريط يأخذ نصف الشاشة
عند أسوأ حالة هو نفسه عيب الشبكة الذي نطارده، وإخفاء الباقي يضيّع معلومة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for name, colour in (
        ("p1.jpg", (200, 40, 40)),
        ("p2.jpg", (40, 200, 40)),
        ("p3.jpg", (40, 40, 200)),
    ):
        Image.new("RGB", (240, 180), colour).save(folder / name, quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def alert_text(alert) -> str:
    texts: list[str] = []
    stack = [alert]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            texts.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(texts)


def prepare(app, library: Library) -> None:
    """حالة فيها كل أصناف التحذير معاً: أشدّها وأهونها."""
    library.entries["a/p1.jpg"].path.unlink()
    library.scan()
    for thumb in library.thumbs_dir.rglob("*"):
        if thumb.is_file():
            thumb.unlink()
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL, fit = NULL")
    library.conn.commit()
    library.record_thumb_failure("a/p2.jpg", "فشل مفتعل")
    # الشاشة تقرأ خريطة الفشل عند بناء نفسها؛ والحالة هنا تُعدّ بعد البناء،
    # فتُحدَّث الخريطة كما يفعل البناء، وإلا صار الاختبار يقيس غيابها.
    app._thumb_failures = library.thumb_failure_map()
    for index in range(1, 6):
        library.notices.append(f"حدث تجريبي رقم {index}")
    library.colour_backfill = (1, 5)


def test_the_heaviest_alert_is_first_and_the_display_only_one_is_last(
    tmp_path: Path,
) -> None:
    app, library = build(tmp_path)
    try:
        prepare(app, library)
        app._rebuild_alerts()

        said = [alert_text(alert) for alert in app._alerts_area.controls]
        assert len(said) >= 5, said
        assert said[0].startswith("ملفاتها مفقودة"), said[0]
        assert "حساب بصمة الألوان" in said[-1], said[-1]
        # المصغرات بعد الأحداث: عرض لا يمنع عملاً.
        # التحذير الذي فيه مسار (سطر تفاصيل) يُقرأ نصّه بعد المسار في الشجرة،
        # فالموضع يُطابق بالمحتوى لا ببداية السطر.
        thumbs_index = next(
            index for index, text in enumerate(said) if "تعذّر تجهيز المصغرات" in text
        )
        events_index = next(
            index for index, text in enumerate(said) if "حدث تجريبي" in text
        )
        assert events_index < thumbs_index, said
    finally:
        library.close()


def test_the_strip_stops_growing_at_a_third_of_the_window(tmp_path: Path) -> None:
    app, library = build(tmp_path)
    try:
        prepare(app, library)
        app._rebuild_alerts()

        cap = int(app.page.height / 3)
        assert app._alerts_host.height == cap, app._alerts_host.height
        assert app._alerts_area.scroll == ft.ScrollMode.AUTO
        # وكل تحذير ما زال في الشريط: الحدّ يُمرّر ولا يُخفي.
        assert len(app._alerts_area.controls) >= 5
    finally:
        library.close()


def test_a_quiet_launch_has_no_fixed_height(tmp_path: Path) -> None:
    """ضدّ المبالغة: تحذير واحد يأخذ ارتفاعه، ولا يترك فراغاً بثلث الشاشة."""
    app, library = build(tmp_path)
    try:
        library.entries["a/p1.jpg"].path.unlink()
        library.scan()
        app._rebuild_alerts()

        assert app._alerts_area.controls, "لا تحذير أصلاً، فالاختبار لا يقيس شيئاً"
        assert app._alerts_host.height is None, app._alerts_host.height
    finally:
        library.close()
