"""إعادة بناء المصغرات كانت 25 دقيقة بلا عدّ وبلا إيقاف.

قيس (09:06): الضغط على «أعِد بناء المصغرات» كان يترك سطراً واحداً ثابتاً «جارٍ
إعادة بناء المصغرات…» بلا عدد وبلا زرّ إيقاف، وصورة 6 ميغابكسل تأخذ 75 مللي
ثانية — أي نحو **25 دقيقة** لمكتبة 20000 صورة. وهي الحالة التي يلقاها كل من
يحدّث نسخته: بصمة القياس الجديدة تجعل كل صوره القديمة «لم تُقس».

صارت الدفعة كبقية دفعات البرنامج: حوار تقدّم بعدّ واسم، وزرّ إيقاف يقف بعد
الصورة الحالية ويقول كم بُني وكم بقي، والزرّ يعود ليكمل.

الاختبار يقيس ما يراه المستخدم أثناء العمل، لا بعد انتهائه: الحوار يُغلق عند
الانتهاء، فقراءته بعده لا تثبت أنه كان هناك.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library
from ui.base import walk_controls


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path, count: int = 20) -> Library:
    for index in range(count):
        path = tmp_path / "Data" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.effect_noise((1200, 900), 30).convert("RGB").save(path, quality=85)
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(100):
        pass
    # كل الصور «لم تُقس» كما في مكتبة جاءت من نسخة قديمة
    library.conn.execute("UPDATE items SET thumb_stamp = NULL")
    library.conn.commit()
    return library


def open_settings(app) -> None:
    app.open_library_dialog()
    app._start_integrity(None)
    app._integrity_thread.join(timeout=60)


def top_dialog(page):
    return page.dialogs[-1] if page.dialogs else None


def find_stop(page):
    """زرّ الإيقاف في حوار إعادة البناء وحده.

    حوار الإعدادات فيه «إيقاف» مخفي لاختبار الأداء، والبحث في آخر حوار بلا
    شرط العنوان يضغطه ويظنّ أنه أوقف إعادة البناء (قيس ذلك في المسح).
    """
    dialog = top_dialog(page)
    if dialog is None:
        return None
    title = getattr(getattr(dialog, "title", None), "value", "")
    if title != "إعادة بناء المصغرات":
        return None
    for control in walk_controls(dialog):
        if getattr(control, "content", None) == "إيقاف" and getattr(control, "on_click", None):
            return control
    return None


def test_the_rebuild_shows_a_count_and_a_stop_while_it_runs(tmp_path: Path) -> None:
    library = build(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        open_settings(app)
        seen: dict[str, object] = {}

        def watch() -> None:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                dialog = top_dialog(page)
                if dialog is not None and find_stop(page) is not None:
                    texts = [
                        getattr(node, "value", "")
                        for node in walk_controls(dialog)
                        if isinstance(getattr(node, "value", ""), str)
                    ]
                    counts = [
                        text
                        for text in texts
                        if "من" in text and any(letter.isdigit() for letter in text)
                    ]
                    if find_stop(page) is not None and counts:
                        seen["count"] = counts[0]
                        seen["stop"] = True
                        return
                time.sleep(0.02)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        app._start_rebuild(None)
        watcher.join(timeout=10)
        app._rebuild_thread.join(timeout=120)
        assert seen.get("stop") is True, "لا زرّ إيقاف أثناء إعادة البناء"
        assert seen.get("count"), "لا عدّ أثناء إعادة البناء"
    finally:
        library.close()


def test_stopping_says_how_many_were_built_and_leaves_the_rest_unmeasured(
    tmp_path: Path,
) -> None:
    library = build(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        open_settings(app)

        def press_stop() -> None:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                stop = find_stop(page)
                if stop is not None:
                    stop.on_click(None)
                    return
                time.sleep(0.02)

        presser = threading.Thread(target=press_stop, daemon=True)
        presser.start()
        app._start_rebuild(None)
        app._rebuild_thread.join(timeout=120)
        presser.join(timeout=10)

        status, _start, rebuild = app._integrity_controls
        report = library.integrity_report()
        assert "أُوقف" in status.value, status.value
        assert report.unmeasured, "لم يبقَ شيء «لم يُقس» بعد الإيقاف"
        assert rebuild.visible, "الزرّ لم يعد ليكمل"
        assert str(len(report.unmeasured)) in status.value, status.value
    finally:
        library.close()
