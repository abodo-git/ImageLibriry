"""إنهاء العمل يُغلق حوار تقدّمه هو، لا رسالة عابرة جاءت فوقه.

قيست العلّة: ``page.pop_dialog`` يُغلق أعلى حوار **مفتوح**. ورسالة عابرة تصل
أثناء العمل — «حُسبت بصمة الألوان لـ6 صور» من عمل خلفي — تصير هي الأعلى،
فيُغلقها الإنهاء ويبقى حوار التقدّم مفتوحاً بعد أن انتهى العمل، والرسالة
الأخيرة «أُوقف التدوير بعد N من M» لا تُرى أبداً.

المطلوب: الحوار الذي فُتح لهذا العمل يُغلق بعينه، سواء جاءت رسالة فوقه أم لا.
"""

from __future__ import annotations

import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image, ImageDraw
from test_stop_waits_then_says_what_stopped import (
    RealThreadPage,
    alerts,
    buttons,
    label,
    texts,
    wait_until,
)

import core
import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_six(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    for index in range(1, 7):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = Image.new("RGB", (160, 120), (index * 30, 20, 40))
        ImageDraw.Draw(picture).rectangle([0, 0, 50, 40], fill=(250, 250, 250))
        picture.save(path)
    return Library(root=root, scan_now=True)


def test_a_stray_toast_does_not_keep_the_progress_dialog_open(tmp_path, monkeypatch):
    library = library_with_six(tmp_path)
    entries = library.all_entries()
    # بصمات الألوان تُحسب هنا قبل إنشاء التطبيق، فلا يبقى عمل خلفي يكتب في
    # الفهرس أثناء القياس. بلا هذا قيس قفلُ فهرس لا سلوك زرّ: «فهرس المكتبة
    # مشغول بعملية أخرى» على آخر صورة.
    library.fill_missing_colours()

    real_rotate = core.Library.rotate_entry
    state = {"in_flight": False}

    def slow_rotate(self, entry, steps: int = 1):
        state["in_flight"] = True
        try:
            time.sleep(0.4)
            return real_rotate(self, entry, steps)
        finally:
            state["in_flight"] = False

    monkeypatch.setattr(core.Library, "rotate_entry", slow_rotate)

    page = RealThreadPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app.selected = {entry.rel_path: entry for entry in entries}
    try:
        app._batch_rotate(None)
        assert wait_until(lambda: alerts(page)), "لم يُفتح حوار التدوير"
        assert wait_until(lambda: state["in_flight"]), "لم تبدأ صورة"

        # رسالة عابرة تصل أثناء العمل، كما يفعل العمل الخلفي في البرنامج.
        app._toast("حُسبت بصمة الألوان لـ6 صور")
        assert page.dialogs[-1] is not alerts(page)[-1], "الرسالة لم تصر الأعلى"

        dialog = alerts(page)[-1]
        stop = next(b for b in buttons(dialog) if label(b) == "إيقاف")
        stop.on_click(None)

        assert wait_until(lambda: not alerts(page), timeout=20.0), (
            "بقي حوار التقدّم مفتوحاً بعد أن انتهى العمل"
        )
        page.join()
        assert wait_until(
            lambda: any("أُوقف التدوير" in text for text in texts(page.dialogs[-1])),
            timeout=5.0,
        ), texts(page.dialogs[-1])
    finally:
        page.join()
        library.close()
