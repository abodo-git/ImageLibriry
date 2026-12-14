"""سطر «جارٍ الإيقاف بعد الصورة الحالية» لا يمحوه نداء تقدّم بعده.

قيست العلّة قبل الإصلاح: حوار الاستيراد، صورة جارية ثانية كاملة، يُضغط «إلغاء»،
وبعد أن تنتهي النسخة الجارية يصل نداء تقدّم فيكتب العدد مكان السطر — قُرئ
«8 من 8» على حوار يقول إنه يقف عند الثامنة. أي أن الزرّ وعد ثم محا وعده، وقرأ
المستخدم أن العمل بلغ آخره.

العلّة كانت في كل حوارات التقدّم لا في واحد: مراسل التقدّم المشترك
(``ui/base.progress_reporter``)، ورسمان في ``ui/dedupe.py``، ورسمان في
``ui/bulk.py``، ورسم في ``ui/settings.py``. كلها تكتب في العنصر نفسه الذي كتب
فيه ``stop_progress`` سطر الإيقاف.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import core
import main as app_module
from core import Library

STOP_LINE = "جارٍ الإيقاف بعد الصورة الحالية …"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class RealThreadPage:
    def __init__(self) -> None:
        self.dialogs: list[object] = []
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = type(
            "W",
            (),
            {"width": 1200, "height": 850, "min_width": 920, "min_height": 640},
        )()
        self.services = type("S", (), {})()
        self.threads: list[threading.Thread] = []

    def add(self, control) -> None:
        pass

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None

    def run_thread(self, handler, *args, **kwargs):
        thread = threading.Thread(target=handler, args=args, kwargs=kwargs, daemon=True)
        self.threads.append(thread)
        thread.start()

    def join(self, timeout: float = 30.0) -> None:
        for thread in self.threads:
            thread.join(timeout)


def alerts(page) -> list[ft.AlertDialog]:
    return [d for d in page.dialogs if isinstance(d, ft.AlertDialog)]


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            found.append(node.value)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def buttons(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, (ft.FilledButton, ft.TextButton, ft.OutlinedButton)):
            found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def label(button) -> str:
    content = getattr(button, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, ft.Text):
        return content.value
    return ""


def wait_until(condition, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_the_import_dialog_keeps_the_stop_line_after_the_next_progress(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    source = tmp_path / "source"
    source.mkdir()
    for index in range(8):
        Image.new("RGB", (300, 220), (index * 20 % 255, 90, 160)).save(
            source / f"p{index:02d}.jpg", quality=90
        )

    real_copy = core.shutil.copy2
    state = {"in_flight": False, "done": 0}

    def slow_copy(*args, **kwargs):
        state["in_flight"] = True
        try:
            time.sleep(0.6)
            return real_copy(*args, **kwargs)
        finally:
            state["in_flight"] = False
            state["done"] += 1

    monkeypatch.setattr(core.shutil, "copy2", slow_copy)

    library = Library(root=root)
    page = RealThreadPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        app._start_import(source)
        assert wait_until(lambda: alerts(page)), "لم يُفتح حوار الاستيراد"
        assert wait_until(lambda: state["in_flight"]), "لم تبدأ نسخة"
        dialog = alerts(page)[-1]
        cancel = next(b for b in buttons(dialog) if label(b) == "إلغاء")
        done_at_click = state["done"]
        cancel.on_click(None)
        assert any(STOP_LINE in text for text in texts(dialog)), texts(dialog)

        # النسخة الجارية تنتهي بعد الضغط، فيصل نداء تقدّم بعده. السطر يبقى.
        assert wait_until(lambda: state["done"] > done_at_click, timeout=10.0), (
            "لم تنته النسخة الجارية"
        )
        time.sleep(0.05)
        said = texts(dialog)
        assert any(STOP_LINE in text for text in said), said
        assert not any(" من " in text for text in said), said

        # وبعد أن وقف: يُغلق الحوار ويقول ما توقف.
        assert wait_until(lambda: not alerts(page), timeout=20.0), "بقي الحوار"
        page.join()
        assert wait_until(
            lambda: any("أُوقف الاستيراد" in text for text in texts(page.dialogs[-1])),
            timeout=5.0,
        ), texts(page.dialogs[-1])
    finally:
        page.join()
        library.close()


def test_the_shared_progress_dialog_keeps_the_stop_line(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root)
    page = RealThreadPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        bar, count, name, stop = app.progress_dialog("تدوير المحدد", 4)
        report = app.progress_reporter(bar, count, name, stop)
        report(1, 4, "أ.jpg")
        assert " من " in count.value, count.value

        dialog = page.dialogs[-1]
        stop_button = next(b for b in buttons(dialog) if label(b) == "إيقاف")
        stop_button.on_click(None)
        assert count.value == STOP_LINE, count.value

        # نداء تقدّم بعد الإيقاف لا يمحو السطر ولا يحرّك الشريط.
        bar_after = bar.value
        report(2, 4, "ب.jpg")
        assert count.value == STOP_LINE, count.value
        assert bar.value == bar_after, bar.value
        assert name.value == "أ.jpg", name.value
    finally:
        library.close()
