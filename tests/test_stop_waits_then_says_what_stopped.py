"""الحالة الثالثة لزر الإيقاف: الحوار يبقى حتى تقف النسخة الجارية، ثم يقول ما توقف.

الانتظار حتى يكون العمل بطيئاً ليس قياساً، بل أمل. هنا يُبطَّأ الناسخ بحقنة
(ثانية كاملة قبل كل نسخة)، ويُضغط الزرّ في **منتصف** نسخة جارية لا في نهايتها:
يُنتظر حتى تبدأ النسخة، ثم يُضغط، ثم يُقاس الترتيب:

1. بعد الضغط والنسخة جارية: الحوار مفتوح، والخيط حيّ، والنصّ يقول «جارٍ الإيقاف
   بعد الصورة الحالية …» لا «أُوقف».
2. في منتصف النسخة الجارية: الحوار ما زال مفتوحاً. لو أُغلق فوراً لسقط هنا.
3. بعد أن تقف: يُغلق، والنسخة التي كانت جارية أُكملت، والجملة الأخيرة تقول
   «أُوقف الاستيراد بعد N من M».

القياس ترتيب لا ساعة: لا حدّ زمني يفصل نجاحاً من فشل، إلا أن تكون النسخة
الجارية قد انتهت قبل أن تُقاس، وهو ما يقول عنه الاختبار صراحةً.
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
        # كـFlet: الحوار يُفتح عند العرض، و``pop_dialog`` يُغلق أعلى **مفتوح**،
        # لا آخر ما أُضيف. بلا هذا التقليد يبدو الإصلاح ناجحاً وهو ليس كذلك.
        dialog.open = True
        self.titles.append(getattr(getattr(dialog, "title", None), "value", "") or "")
        self.dialogs.append(dialog)

    def pop_dialog(self):
        for dialog in reversed(self.dialogs):
            if getattr(dialog, "open", False):
                dialog.open = False
                return dialog
        return None

    def run_thread(self, handler, *args, **kwargs):
        thread = threading.Thread(target=handler, args=args, kwargs=kwargs, daemon=True)
        self.threads.append(thread)
        thread.start()

    def join(self, timeout: float = 30.0) -> None:
        for thread in self.threads:
            thread.join(timeout)


def alerts(page) -> list[ft.AlertDialog]:
    """الحوارات المفتوحة فقط: حوار أُغلق لا يُعدّ معروضاً."""
    return [
        d
        for d in page.dialogs
        if isinstance(d, ft.AlertDialog) and getattr(d, "open", True)
    ]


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
    for index in range(8):
        Image.new("RGB", (300, 220), (index * 20 % 255, 90, 160)).save(
            source / f"p{index:02d}.jpg", quality=90
        )

    real_copy = core.shutil.copy2
    state = {"in_flight": False, "done": 0}

    def slow_copy(*args, **kwargs):
        state["in_flight"] = True
        try:
            time.sleep(1.0)  # النسخة الجارية ثانية كاملة: تُقاس في منتصفها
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

        # (1) الضغط وقع ونسخة جارية: الحوار مفتوح، والخيط حيّ، والكلمة تنتظر.
        assert state["in_flight"], "الضغط وقع بعد أن انتهت النسخة الجارية"
        assert alerts(page), "أُغلق الحوار في اللحظة نفسها التي ضُغط فيها"
        # الخيط بالاسم لا بالترتيب: التطبيق يفتح خيوطاً أخرى (بناء التنبيهات)
        # بعد خيط الاستيراد، فـ``threads[-1]`` قد يكون خيطاً انتهى. قيس ذلك:
        # سقط هذا السطر على ويندوز وحده والحوار مفتوح، أي أن الخيط المختار لم
        # يكن الناسخ.
        worker = next(t for t in page.threads if "_run_import" in t.name)
        assert worker.is_alive(), "العمل لم يكن جارياً"
        assert wait_until(
            lambda: any("بعد الصورة الحالية" in text for text in texts(dialog)),
            timeout=5.0,
        ), texts(dialog)
        assert not any("أُوقف الاستيراد" in text for text in texts(page.dialogs[-1]))

        # (2) في منتصف النسخة الجارية: الحوار ما زال مفتوحاً.
        time.sleep(0.2)
        assert state["in_flight"], "انتهت النسخة الجارية قبل أن تُقاس"
        assert alerts(page), "أُغلق الحوار والعمل جارٍ"

        # (3) بعد أن وقفت: يُغلق، والنسخة الجارية أُكملت، والجملة تقول ما توقف.
        assert wait_until(lambda: not alerts(page), timeout=30.0), (
            "بقي الحوار بعد أن وقف العمل"
        )
        assert state["done"] > done_at_click, "لم تُكمل النسخة التي كانت جارية"
        page.join()
        assert wait_until(
            lambda: any("أُوقف الاستيراد" in text for text in texts(page.dialogs[-1])),
            timeout=5.0,
        ), texts(page.dialogs[-1])
        said = " ".join(texts(page.dialogs[-1]))
        assert " من " in said, said  # «بعد N من M»
        added = library.summary_counts()["ok"]
        assert 0 < added < 8, f"لم يتوقف الاستيراد فعلاً: أُضيف {added} من 8"
    finally:
        page.join()
        library.close()
