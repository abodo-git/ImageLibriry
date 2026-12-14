"""كل حوار يُغلق بعينه: رسالة عابرة فوقه لا تُبتلع، ولا يبقى هو معلّقاً.

``page.pop_dialog`` يُغلق أعلى حوار **مفتوح**، لا الحوار الذي فتحه العمل.
فرسالة عابرة (SnackBar) تصل أثناء حوار — «حُسبت بصمة الألوان»، أو تحذير
تصدير — تصير هي الأعلى، فيُغلقها الإنهاء ويبقى الحوار مفتوحاً بلا نهاية.

في هذا المستودع: الحوار يُفتح بـ``open_dialog`` ويُغلق بـ``close_dialog``،
و``page.pop_dialog`` ممنوع. وهذا الاختبار يقيس الأمرين: المنع في المصدر،
والسلوك على حوارات حقيقية.
"""

from __future__ import annotations

import re
from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda: None)


class FakePage:
    """صفحة تُقلّد Flet: الحوار يُفتح عند العرض، والمكدّس يحفظ الترتيب."""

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

    def add(self, control) -> None:
        pass

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        dialog.open = True
        self.dialogs.append(dialog)

    def pop_dialog(self):
        for dialog in reversed(self.dialogs):
            if getattr(dialog, "open", False):
                dialog.open = False
                return dialog
        return None

    def run_thread(self, handler, *args, **kwargs):  # لا خيوط في هذا الاختبار
        handler(*args, **kwargs)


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


def open_dialogs(page) -> list[object]:
    return [d for d in page.dialogs if getattr(d, "open", False)]


def test_no_page_pop_dialog_is_left_in_the_ui() -> None:
    """``page.pop_dialog`` ممنوع: يُغلق حواراً لم يفتحه من ينادي عليه."""
    offenders: list[str] = []
    for path in sorted(ROOT.glob("ui/*.py")) + [ROOT / "main.py"]:
        # بترميز صريح: ترميز ويندوز الافتراضي cp1252 لا يقرأ العربية، وسقط
        # هذا الحارس على ويندوز وحده بـUnicodeDecodeError قبل أن يقرأ سطراً.
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if re.search(r"\.pop_dialog\(", line):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert not offenders, offenders


# موضع واحد مسموح بالاسم: حوار «البرنامج يعمل بالفعل» عند الإقلاع، خارج
# الشاشات، ولا شيء آخر يُرفع في تلك اللحظة، ولا مكدّس للشاشة بعد. استثناء
# مكتوب أرخص من مكدّس ثانٍ في main؛ وأي موضع جديد يُسقط هذا الاختبار.
ALLOWED_SHOW_DIALOG = {
    ("ui/base.py", "open_dialog"): "المكان الوحيد الذي يفتح حواراً للشاشة",
    ("ui/base.py", "_toast"): "رسالة عابرة لا تُغلق بـclose_dialog",
    ("ui/base.py", "_toast_undo"): "رسالة عابرة مع زر تراجع",
    ("main.py", "main"): "حوار النسخة الثانية عند الإقلاع: خارج الشاشات",
}


def show_dialog_sites() -> set[tuple[str, str]]:
    """كل موضع ينادي ``show_dialog``، ومعه الدالة التي تحويه."""
    import ast

    found: set[tuple[str, str]] = set()
    for path in sorted(ROOT.glob("ui/*.py")) + [ROOT / "main.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in ast.walk(node):
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "show_dialog"
                ):
                    # المفتاح بفاصل واحد على الجهازين: لا ``as_posix`` (قاعدة
                    # المستودع)، ولا شرطة ويندوز تختلف عن لينكس.
                    where = str(path.relative_to(ROOT)).replace("\\", "/")
                    found.add((where, node.name))
    return found


def test_only_the_named_places_open_dialogs_directly() -> None:
    """``page.show_dialog`` مسموح في المواضع المسماة وحدها، لا بالصمت."""
    unexpected = show_dialog_sites() - set(ALLOWED_SHOW_DIALOG)
    assert not unexpected, [
        f"{name}:{where} — افتح الحوار بـopen_dialog" for name, where in unexpected
    ]
    # والمواضع المسماة موجودة فعلاً: استثناء لا يشير إلى شيء لا يحرس شيئاً.
    assert show_dialog_sites() == set(ALLOWED_SHOW_DIALOG)


def test_the_import_dialog_closes_itself_and_a_toast_survives(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app.open_import_dialog()
        dialog = page.dialogs[-1]
        app._toast("رسالة عابرة أثناء الحوار")
        toast = page.dialogs[-1]
        assert toast is not dialog

        cancel = next(b for b in buttons(dialog) if label(b) == "إلغاء")
        cancel.on_click(None)

        assert getattr(dialog, "open", False) is False, "بقي حوار الاستيراد مفتوحاً"
        assert getattr(toast, "open", False) is True, "ابتُلعت الرسالة العابرة"
        assert toast in page.dialogs
    finally:
        library.close()


def test_the_export_dialog_closes_itself_and_a_toast_survives(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (30, 60, 90)).save(folder / "p.jpg")
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        entry = library.all_entries()[0]
        app.open_export_folder_dialog(entry)
        dialog = page.dialogs[-1]
        app._toast("رسالة عابرة أثناء الحوار")
        toast = page.dialogs[-1]
        assert toast is not dialog

        close = next(b for b in buttons(dialog) if label(b) == "إغلاق")
        close.on_click(None)

        assert getattr(dialog, "open", False) is False, "بقي حوار التصدير مفتوحاً"
        assert getattr(toast, "open", False) is True, "ابتُلعت الرسالة العابرة"
    finally:
        library.close()


def test_the_picker_dialog_closes_itself_and_a_toast_survives(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app._picker_unavailable("مجلد")
        dialog = page.dialogs[-1]
        app._toast("رسالة عابرة أثناء الحوار")
        toast = page.dialogs[-1]

        ok = next(b for b in buttons(dialog) if label(b) == "حسناً")
        ok.on_click(None)

        assert getattr(dialog, "open", False) is False
        assert getattr(toast, "open", False) is True
    finally:
        library.close()
