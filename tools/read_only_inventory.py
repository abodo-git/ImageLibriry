"""جرد أزرار «للعرض فقط»: كل زرّ في كل شاشة، وما يقع عند ضغطه.

القائمة بالأسماء لا تُكمل: قيس (02:01) أن ستة أزرار كاتبة في شاشة التفاصيل
بقيت مفعّلة لأن معالجاتها محلية. فالوحدة هنا **الأزرار** لا الأسماء: يُبنى
كل شاشة على مكتبة للقراءة فقط، ويُجمع كل زرّ فيها، ثم يُضغط كل زرّ في تطبيق
جديد ويُصنّف إلى واحد من أربعة:

- ``disabled``: معطّل قبل الضغط (المطلوب لكل كاتب).
- ``refuses``: ضُغط فردّ بجملة «للعرض فقط».
- ``writes``: ضُغط فتغيّر شيء في مجلد المكتبة — عيب.
- ``unmeasured``: لم يُقَس (منتقٍ لا يفتح، أو خطأ، أو لا أثر يُقرأ).

التشغيل: ``.venv/bin/python tools/read_only_inventory.py``
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import flet as ft

ft.BaseControl.update = lambda self: None

from PIL import Image  # noqa: E402

import main as app_module  # noqa: E402
from core import Library  # noqa: E402
from ui.base import walk_controls  # noqa: E402

REFUSAL = "للعرض فقط"


def build_library(root: Path, read_only: bool) -> Library:
    if not (root / "library.db").exists():
        for index in range(4):
            path = root / "Data" / ("a" if index % 2 else "b") / f"p{index}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (200, 150), (index * 40, 30, 60)).save(path)
        library = Library(root=root, scan_now=True)
        while library.fill_missing_thumbs(50):
            pass
        # الـWAL يُفرَّغ قبل الغلق: قاعدة بـWAL غير مطبَّق تُقرأ ناقصة إذا صار
        # الملف للقراءة فقط (قيس: «no such table: duplicate_members»).
        library.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        library.close()
    for stray in root.glob("library.db-*"):
        stray.unlink(missing_ok=True)
    for path in root.glob("library.db"):
        os.chmod(path, 0o444 if read_only else 0o644)
    return Library(root=root, scan_now=False)


def new_app(root: Path):
    from test_rotate_batch import FakePage

    library = build_library(root, read_only=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    return app, page, library


def tree_fingerprint(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.startswith("library.db"):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(str(path.stat().st_size).encode())
            digest.update(str(int(path.stat().st_mtime)).encode())
    return digest.hexdigest()


SCREENS = ("library", "detail", "crop", "settings", "trash")


def render(app, screen: str) -> list:
    """يبني الشاشة المطلوبة ويعيد ما يُقرأ منها: الشجرة، أو الحوار المفتوح."""
    entry = app.library.all_entries()[0]
    if screen == "library":
        app.show_library()
        return [app.root]
    if screen == "detail":
        app.show_library()
        app.show_detail(entry)
        return [app.root]
    if screen == "crop":
        app.show_crop(entry, return_to_detail=False)
        return [app.root]
    if screen == "settings":
        app.open_library_dialog()
        return list(app.page.dialogs[-1:])
    if screen == "trash":
        app._show_trash_dialog()
        return list(app.page.dialogs[-1:])
    raise ValueError(screen)


def collect(roots: list) -> list[tuple[str, ft.Control]]:
    found: list[tuple[str, ft.Control]] = []
    for root in roots:
        for control in walk_controls(root):
            label = getattr(control, "content", None) or getattr(control, "text", None)
            if isinstance(label, str) and getattr(control, "on_click", None):
                found.append((label, control))
    return found


def dialog_text(page) -> str:
    return " ".join(
        getattr(node, "value", "") or ""
        for dialog in page.dialogs
        for node in walk_controls(dialog)
        if isinstance(getattr(node, "value", ""), str)
    )


def classify(pristine: Path, screen: str, label: str) -> tuple[str, str]:
    """يضغط الزرّ في تطبيق جديد على نسخة من المكتبة. يعيد (الحالة، السبب).

    كل ضغطة على نسخة جديدة: ضغطة تُغيّر الحال (فهرس جديد، حذف) لا تُلوّث
    قياس التي بعدها - قيس ذلك: ضغط «ابنِ فهرساً جديداً» ترك المكتبة بلا صفوف
    فسقط الجرد في الضغطة التالية.
    """
    import shutil
    import tempfile

    work = Path(tempfile.mkdtemp(prefix="inv-")) / "lib"
    shutil.copytree(pristine, work)
    for path in work.glob("library.db"):
        os.chmod(path, 0o444)
    root = work
    app, page, library = new_app(root)
    try:
        roots = render(app, screen)
        target = None
        for text, control in collect(roots):
            if text == label:
                target = control
                break
        if target is None:
            return "unmeasured", "الزرّ لم يُوجد عند إعادة البناء"
        # البصمة بعد الرسم لا قبله: الرسم نفسه قد يكتب (مصغرة، بصمة لون)،
        # فتُنسب كتابته إلى الزرّ. والقراءة أيضاً: نصوص الحوارات القائمة قبل
        # الضغط تُطرح، وإلا نُسب رفضٌ سابق إلى زرّ لا يكتب.
        before = tree_fingerprint(root)
        said_before = dialog_text(page)
        try:
            result = target.on_click(None)
            if hasattr(result, "__await__"):
                import asyncio

                asyncio.run(result)
        except Exception as exc:  # noqa: BLE001 - الخطأ نفسه نتيجة تُسجّل
            return "unmeasured", f"رفع {type(exc).__name__}"
        after = tree_fingerprint(root)
        said = dialog_text(page)
        said = said[len(said_before):] if len(said) > len(said_before) else ""
        if after != before:
            return "writes", "تغيّر مجلد المكتبة بعد الضغط"
        if REFUSAL in said:
            return "refuses", "قال «للعرض فقط»"
        return "no-write", "ضُغط ولا أثر في مجلد المكتبة (تنقّل أو حوار)"
    finally:
        library.close()


def inventory(root: Path) -> list[tuple[str, str, str, str]]:
    """الجرد كاملاً: (الشاشة، الزرّ، الحالة، السبب). يُنادى من الاختبار أيضاً."""
    rows: list[tuple[str, str, bool]] = []
    for screen in SCREENS:
        app, page, library = new_app(root)
        try:
            roots = render(app, screen)
            for label, control in collect(roots):
                rows.append((screen, label, bool(control.disabled)))
        finally:
            library.close()
    seen: dict[tuple[str, str], int] = {}
    final: list[tuple[str, str, str, str]] = []
    for screen, label, disabled in rows:
        key = (screen, label)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            continue
        if disabled:
            final.append((screen, label, "disabled", "معطّل قبل الضغط"))
            continue
        outcome, why = classify(root, screen, label)
        final.append((screen, label, outcome, why))
    return final


def main() -> int:
    root = Path("/tmp/readonly-inventory")
    final = inventory(root)
    print("| الشاشة | الزرّ | الحالة | لماذا |")
    print("|---|---|---|---|")
    for screen, label, outcome, why in final:
        print(f"| {screen} | {label[:40]} | {outcome} | {why} |")
    counts: dict[str, int] = {}
    for row in final:
        counts[row[2]] = counts.get(row[2], 0) + 1
    print("\nالمجموع:", len(final), counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
