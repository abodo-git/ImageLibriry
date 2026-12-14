"""الحالة الثالثة لزر الإيقاف: الحوار يبقى حتى يقف العمل، ثم يُغلق ويقول ما توقف.

الانتظار حتى يكون العمل بطيئاً ليس قياساً. هنا يُبطَّأ الناسخ بحقنة (نوم قصير
قبل كل نسخة) فيكون العمل جارياً باليقين لحظة الضغط، ثم يُقاس بالترتيب:

1. بعد الضغط والعمل جارٍ: الحوار **مفتوح**، والنصّ يقول «جارٍ الإيقاف بعد
   الصورة الحالية …» لا «أُوقف».
2. بعد أن يقف العمل: الحوار **أُغلق**، والجملة الأخيرة تقول ما توقف وما تمّ.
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


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


class RealThreadPage:
    """صفحة حواراتها متتبَّعة وخيطها حقيقي ولا يُنتظر: العمل يبقى جارياً."""

    def __init__(self) -> None:
        self.dialogs: list[object] = []
        self.titles: list[str] = []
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
        self.titles.append(getattr(getattr(dialog, "title", None), "value", "") or "")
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


def test_the_dialog_stays_until_the_work_stops_then_says_what_stopped(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    source = tmp_path / "source"
    source.mkdir()
    for index in range(12):
        Image.new("RGB", (300, 220), (index * 5 % 255, 90, 160)).save(
            source / f"p{index:02d}.jpg", quality=90
        )

    real_copy = core.shutil.copy2
    copied = {"count": 0}

    def slow_copy(*args, **kwargs):
        copied["count"] += 1
        time.sleep(0.40)  # النسخ بطيء باليقين، لا بالأمل: صورة جارية 0.4s
        return real_copy(*args, **kwargs)

    monkeypatch.setattr(core.shutil, "copy2", slow_copy)

    library = Library(root=root)
    page = RealThreadPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        app._start_import(source)
        assert wait_until(lambda: alerts(page)), "لم يُفتح حوار الاستيراد"
        assert wait_until(lambda: copied["count"] >= 1), "لم يبدأ النسخ"

        dialog = alerts(page)[-1]
        cancel = next(b for b in buttons(dialog) if label(b) == "إلغاء")
        clicked_at = time.monotonic()
        cancel.on_click(None)

        # (1) العمل جارٍ: الحوار مفتوح، والكلمة تقول إنه ينتظر.
        assert alerts(page), "أُغلق الحوار في اللحظة نفسها التي ضُغط فيها"
        worker = page.threads[-1]
        assert worker.is_alive(), "العمل لم يكن جارياً"
        assert wait_until(
            lambda: any("بعد الصورة الحالية" in text for text in texts(dialog)),
            timeout=5.0,
        ), texts(dialog)
        assert not any("أُوقف الاستيراد" in text for text in texts(page.dialogs[-1]))

        # (2) بعد التوقف: أُغلق، والجملة تقول ما توقف وما تمّ.
        assert wait_until(lambda: not alerts(page)), "بقي الحوار بعد أن وقف العمل"
        closed_after = time.monotonic() - clicked_at
        page.join()
        # لم يُغلق فوراً: انتظر الصورة الجارية (0.4s). الحدّ 0.15s يستبعد
        # الإغلاق اللحظي ويترك هامشاً لبطء الآلة.
        assert closed_after >= 0.15, f"أُغلق بعد {closed_after:.2f}s فقط"
        assert wait_until(
            lambda: any("أُوقف الاستيراد" in text for text in texts(page.dialogs[-1])),
            timeout=5.0,
        ), texts(page.dialogs[-1])
        said = " ".join(texts(page.dialogs[-1]))
        assert " من " in said, said  # «بعد N من M»
        added = library.summary_counts()["ok"]
        assert 0 < added < 12, f"لم يتوقف الاستيراد فعلاً: أُضيف {added} من 12"
    finally:
        page.join()
        library.close()
