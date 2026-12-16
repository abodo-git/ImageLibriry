"""جرد أزرار المكتبة القابلة للكتابة: كل زرّ في كل شاشة، وما يقع عند ضغطه.

نظير `read_only_inventory.py`، وسببه نفسه: الأسماء لا تُكمل. الجرد القابل
للكتابة كان يُبنى زرّاً زرّاً باختيار من يكتب الاختبار، فبقيت أزرار لم تُضغط
قط. والوحدة هنا **الأزرار**: يُبنى كل شاشة على نسخة من مكتبة قابلة للكتابة،
ثم يُضغط كل زرّ في تطبيق جديد على نسخة جديدة، ويُصنَّف إلى واحد من:

- ``raised``: خرج من المعالج استثناء غير ملتقط — عيب، لأن الفلت يبتلعه
  والمستخدم لا يقرأ شيئاً.
- ``silent``: ضُغط فلم يتغيّر شيء ولم يُقل شيء — عيب محتمل، يُقرأ سطره.
- ``said``: ضُغط فقيلت جملة (ونصّها في العمود).
- ``wrote``: ضُغط فتغيّر مجلد المكتبة، ولم يُقل شيء.
- ``wrote+said``: كتب وقال.
- ``dialog``: فتح حواراً.
- ``hidden``: زرّ غير معروض (`visible=False`) — لا يُضغط، فليس سؤالاً.
- ``unmeasured``: لم يُقَس (زرّ لم يُوجد، أو حوار لا يُفتح بلا واجهة).

**وحدوده مكتوبة هنا لأنه لا يحرس كل شيء:** يضغط أزراراً `visible=False` أيضاً
(فتظهر «إيقاف» و«نسخ المسار» كأنها لا تفعل شيئاً، وهي لا تُعرض أصلاً)، ولا يرى
تغييراً يقع في البكسلات وحدها (تكبير الصورة، تحريك إطار القص) فيسمّيه ``silent``.
فقراءة الجدول: ``raised`` عيب مؤكد، و``silent`` سؤال يُفتح لا حكم.

التشغيل: ``.venv/bin/python tools/writable_inventory.py``
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import flet as ft

ft.BaseControl.update = lambda self: None

from PIL import Image  # noqa: E402

import main as app_module  # noqa: E402
from core import Library  # noqa: E402
from ui.base import walk_controls  # noqa: E402

# شاشات الجرد. شاشة التكرار وشاشة الألوان تُفتحان من شريط المكتبة بحواراتهما،
# فتُضافان حين يُقاس ما بداخلهما من أزرار على حدة.
SCREENS = (
    "library",
    "detail",
    "crop",
    "settings",
    "trash",
    "trash-confirm",
    "colour",
    "dedupe",
)


def build_pristine(root: Path) -> None:
    """مكتبة نظيفة: أربع صور، مصغراتها مبنية، وفيها سلة وتصنيفان."""
    if (root / "library.db").exists():
        return
    for index in range(5):
        path = root / "Data" / ("a" if index % 2 else "b") / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 150), (index * 40, 30, 60)).save(path)
    # نسختان متطابقتان مربوطتان كتكرار: بلا مجموعة مسجّلة لا تفتح نافذة
    # المراجعة، فتبقى أزرارها (نقل/تخطّي) خارج الجرد.
    twin = root / "Data" / "b" / "twin.jpg"
    shutil.copy2(root / "Data" / "b" / "p0.jpg", twin)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.link_duplicates(["b/p0.jpg", "b/twin.jpg"])
    # سلة فيها صفّان: واحد ملفه قائم (يُستعاد) وواحد ذهب ملفه من القرص (لا
    # يُستعاد، ويحتاج الحذف النهائي). زرّ يُرى مع سلة فارغة فقط لم يُقَس.
    for rel in ("a/p1.jpg", "a/p3.jpg"):
        entry = library.entries.get(rel)
        if entry is not None:
            library.trash(entry)
    # ملف الصفّ الثاني يُحذف من السلة نفسها (الملف انتقل إلى Trash عند الحذف)،
    # فيصير صفًّا «ملفها غير موجود» لا يُستعاد ويحتاج الحذف النهائي.
    for gone in (root / "Trash").rglob("p3.jpg"):
        gone.unlink(missing_ok=True)
    library.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    library.close()


def new_app(root: Path):
    from test_rotate_batch import FakePage

    # إعدادات البرنامج تُحوَّل إلى مجلد المكتبة المؤقتة: قيس (07:50) أن الجرد
    # كان يكتب في إعدادات المستخدم الحقيقية — سبعة ملفات `selftest-*.log` في
    # `~/.config/ImageLibriry` — وأن حالةً محفوظة هناك (طيّ قسم التصنيفات)
    # تغيّر ما يُبنى في التشغيل التالي، فيقيس الجرد شيئاً غير الذي قاسه أمس.
    settings_dir = root.parent / "config"
    settings_dir.mkdir(parents=True, exist_ok=True)
    # المسار يختلف بالنظام: ``settings_file`` يقرأ APPDATA على ويندوز و
    # XDG_CONFIG_HOME على لينكس. ضبط الأول وحده كان يترك الجرد على ويندوز
    # يكتب في إعدادات المستخدم الحقيقية — قيس بسقوط الاختبار هناك.
    os.environ["XDG_CONFIG_HOME"] = str(settings_dir)
    os.environ["APPDATA"] = str(settings_dir)

    library = Library(root=root, scan_now=False)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    return app, page, library


def tree_paths(root: Path) -> set[str]:
    """مسارات الملفات في المكتبة: بها يُقال **ماذا** تغيّر لا أنه تغيّر."""
    return {
        # فاصل واحد في الجدول على كل نظام: النصّ المقارن في الاختبارات لا
        # يجوز أن يعتمد على فاصل المسار (سقط على ويندوز مرة، والدرس مكتوب).
        str(path.relative_to(root)).replace(os.sep, "/")
        for path in root.rglob("*")
        if path.is_file() and not path.name.startswith("library.db")
    }


def describe_change(before: set[str], after: set[str]) -> str:
    added = sorted(after - before)
    removed = sorted(before - after)
    parts: list[str] = []
    if added:
        parts.append("أُضيف: " + "، ".join(added[:2]))
    if removed:
        parts.append("أُزيل: " + "، ".join(removed[:2]))
    return "؛ ".join(parts)


def tree_fingerprint(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.startswith("library.db"):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(str(path.stat().st_size).encode())
            digest.update(str(int(path.stat().st_mtime)).encode())
    return digest.hexdigest()


def render(app, screen: str) -> list:
    entry = app.library.all_entries()[0]
    if screen == "library":
        app.show_library()
        # الشريط الجانبي يُبنى في حاوية خاصة به، لا داخل ``root``: بلا ضمّه
        # كانت أزراره (السلة، التكرارات، التصنيفات، «الكل») خارج الجرد.
        host = getattr(app, "sidebar_host", None)
        return [app.root] + ([host] if host is not None else [])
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
    if screen == "dedupe":
        app.show_library()
        app._dedupe_scan()
        scanner = getattr(app, "dedupe_scanner", None)
        if scanner is not None:
            scanner.stop()
        return list(app.page.dialogs[-1:])
    if screen == "trash-confirm":
        # أزرار التأكيد نفسها: «حذف نهائياً» و«إلغاء». تُفتح بالضغط على «حذف
        # نهائي» في صفّ السلة، فلا تُقاس بلا صفّ.
        app._show_trash_dialog()
        for text, control in collect(list(app.page.dialogs[-1:])):
            if text.startswith("حذف نهائي"):
                control.on_click(None)
                break
        return list(app.page.dialogs[-1:])
    if screen == "colour":
        # نافذة مقارنة الألوان تُفتح من شريط المكتبة، وأزرارها في حوارها.
        app.show_library()
        for text, control in collect([app.root]):
            if text == "مقارنة الألوان":
                control.on_click(None)
                break
        return list(app.page.dialogs[-1:])
    raise ValueError(screen)


def label_of(control) -> str:
    """اسم الزرّ: نصّه إن كان نصاً، وإلا أول نصّ داخل شكله.

    أزرار نافذة الألوان بلا ``content`` نصّي (أيقونة ونصّ داخل صفّ)، فكانت
    تُجمع بلا اسم وتُسقط من الجرد كأنها غير موجودة.
    """
    content = getattr(control, "content", None)
    if isinstance(content, str):
        return content
    # أطول نصّ غير رقمي داخل الشكل: أزرار الشريط الجانبي تحمل عدد صورها بجانب
    # اسمها، فكان الاسم يُقرأ «0» أو «4» — ويُضغط حينها زرّ آخر بالعدد نفسه.
    best = ""
    for node in walk_controls(control):
        for attr in ("text", "value"):
            got = getattr(node, attr, None)
            if not isinstance(got, str) or not got:
                continue
            if got.strip().isdigit():
                continue
            if len(got) > len(best):
                best = got
    if best:
        return best
    # زرّ بلا نصّ (أيقونة وعدد فقط، كصفّ السلة): يُضغط باسم موضعي، لأن إسقاطه
    # من الجرد أسوأ من تسميته بوصفه — الجرد يضغط كل زرّ، والمجهول يُقال مجهولاً.
    return ""


def collect(roots: list) -> list[tuple[str, ft.Control]]:
    found: list[tuple[str, ft.Control]] = []
    # الترقيم بين الأزرار وحدها، لا بين كل عناصر الشجرة: رقم يتغيّر بتغيّر
    # عنصر آخر لا يُعيد إيجاد الزرّ في التطبيق الجديد (قيس: صار unmeasured).
    unnamed: dict[str, int] = {}
    repeats: dict[str, int] = {}
    for root in roots:
        for control in walk_controls(root):
            if not getattr(control, "on_click", None):
                continue
            label = label_of(control)
            if label:
                # أزرار بالاسم نفسه (بطاقات صور بتاريخ واحد): تُرقَّم، وإلا
                # سقطت كلها إلا واحدة من الجرد.
                repeats[label] = repeats.get(label, 0) + 1
                if repeats[label] > 1:
                    label = f"{label} ({repeats[label]})"
            if not label:
                kind = type(control).__name__
                unnamed[kind] = unnamed.get(kind, 0) + 1
                label = f"<بلا اسم {kind} #{unnamed[kind]}>"
            found.append((label, control))
    return found


def screen_signature(app, page) -> tuple:
    """ما يُرى على الشاشة: أسماء الأزرار والنصوص، وآخر حوار مفتوح.

    بلا هذا التوقيع كان كل زرّ ينقل الشاشة أو يعيد رسمها يُصنَّف «silent»،
    والجدول يقول «لا أثر ولا كلمة» عن زرّ فعل شيئاً مرئياً.
    """
    texts: list[str] = []
    roots = [app.root] + list(page.dialogs[-1:])
    for root in roots:
        for control in walk_controls(root):
            for attr in ("content", "text", "value", "error"):
                got = getattr(control, attr, None)
                if isinstance(got, str) and got:
                    texts.append(got)
            # الهندسة أيضاً: تكبير الصورة وتحريك إطار القص لا يغيّران نصّاً،
            # فكان الزرّ الذي يفعل ذلك يُقرأ «silent» وهو يعمل.
            for attr in ("width", "height", "left", "top", "scale", "rotate", "offset"):
                got = getattr(control, attr, None)
                if isinstance(got, (int, float, list, tuple)):
                    texts.append(f"{attr}={got}")
    for attr in ("_zoom", "_offset", "_box", "_aspect", "_aspect_name"):
        got = getattr(app, attr, None)
        if isinstance(got, (int, float, str, list, tuple)):
            texts.append(f"{attr}={got}")
    return tuple(texts)


def said_text(page, before: int) -> str:
    """ما قيل بعد الضغط: نصوص الحوارات التي ظهرت بعده."""
    fresh = page.dialogs[before:]
    text = " ".join(
        # ``error`` أيضاً: «استخدم هذا المسار» بحقل فارغ يكتب سببه في خطأ
        # الحقل لا في حوار، وكان الجرد يقرأه «silent» وهو يقول.
        (getattr(node, "value", "") or "") + " " + (getattr(node, "error", "") or "")
        for dialog in fresh
        for node in walk_controls(dialog)
        if isinstance(getattr(node, "value", ""), str)
    )
    return " ".join(text.split())


# الحالات التي يحتاجها زرّ ليفعل شيئاً. بلا هذا كان الزرّ الذي يحتاج تكبيراً
# أو إطاراً أصغر يُقرأ «silent»، والجدول يقول «لا أثر» عن زرّ يعمل.
PREPARE: dict[tuple[str, str], str] = {
    ("detail", "تصغير"): "zoom-in",
    ("detail", "ملء"): "zoom-in",
    ("crop", "تصغير"): "zoom-in",
    ("crop", "ملء"): "zoom-in",
    ("crop", "تحديد الكل"): "shrink-box",
    ("crop", "حر"): "choose-1-1",
    ("crop", "تصفير"): "tilt",
}


def prepare(app, screen: str, label: str) -> None:
    """يهيّئ الحالة التي يحتاجها الزرّ قبل قياسه."""
    step = PREPARE.get((screen, label))
    if step is None:
        return
    entry = app.library.all_entries()[0]
    if step == "zoom-in":
        for text, control in collect([app.root]):
            if text == "تكبير":
                control.on_click(None)
                control.on_click(None)
                return
        raise LookupError("لا زرّ تكبير في هذه الشاشة")
    if step == "shrink-box":
        app._box = (0.2, 0.2, 0.6, 0.6)
        app._draw()
        return
    if step == "choose-1-1":
        for text, control in collect([app.root]):
            if text == "1:1":
                control.on_click(None)
                return
        raise LookupError("لا زرّ 1:1 في هذه الشاشة")
    if step == "tilt":
        app.library.set_angle(entry, 4.0)
        app.show_crop(entry, return_to_detail=False)
        return
    raise ValueError(step)


def press_once(pristine: Path, screen: str, label: str) -> tuple[str, str]:
    work = Path(tempfile.mkdtemp(prefix="winv-")) / "lib"
    shutil.copytree(pristine, work)
    app, page, library = new_app(work)
    try:
        roots = render(app, screen)
        target = None
        for text, control in collect(roots):
            if text == label:
                target = control
                break
        if target is None:
            return "unmeasured", "الزرّ لم يُوجد عند إعادة البناء"
        if getattr(target, "visible", True) is False:
            return "hidden", "غير معروض (visible=False)، فلا يُضغط"
        prepared = ""
        try:
            prepare(app, screen, label)
        except (LookupError, ValueError) as exc:
            prepared = f" (تعذّر التحضير: {exc})"
        else:
            # بعد التحضير يُعاد إيجاد الزرّ: التحضير قد يعيد بناء الشاشة.
            for text, control in collect([app.root] + list(page.dialogs[-1:])):
                if text == label:
                    target = control
                    break
        before = tree_fingerprint(work)
        before_paths = tree_paths(work)
        before_dialogs = len(page.dialogs)
        before_top = page.dialogs[-1] if page.dialogs else None
        before_screen = screen_signature(app, page)
        try:
            result = target.on_click(None)
            if hasattr(result, "__await__"):
                asyncio.run(result)
        except Exception as exc:  # noqa: BLE001 - الخطأ نفسه نتيجة تُسجّل
            return "raised", f"{type(exc).__name__}: {exc}"[:120]
        after = tree_fingerprint(work)
        said = said_text(page, before_dialogs)
        wrote = after != before
        if said and wrote:
            change = describe_change(before_paths, tree_paths(work))
            return "wrote+said", (change + " | " + said + prepared)[:130]
        if said:
            return "said", (said + prepared)[:110]
        if wrote:
            return "wrote", (describe_change(before_paths, tree_paths(work)) + prepared)
        opened = len(page.dialogs) > before_dialogs or (
            page.dialogs and page.dialogs[-1] is not before_top
            and isinstance(page.dialogs[-1], ft.AlertDialog)
        )
        if opened:
            return "dialog", "فتح حواراً"
        if screen_signature(app, page) != before_screen:
            return "screen", ("تغيّرت الشاشة (تنقّل أو إعادة رسم) بلا كلمة" + prepared)
        return "silent", "لا أثر ولا كلمة"
    finally:
        library.close()
        shutil.rmtree(work.parent, ignore_errors=True)


def inventory(pristine: Path) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str]] = []
    for screen in SCREENS:
        app, page, library = new_app(pristine)
        try:
            for label, _control in collect(render(app, screen)):
                rows.append((screen, label))
        finally:
            library.close()
    seen: set[tuple[str, str]] = set()
    final: list[tuple[str, str, str, str]] = []
    for screen, label in rows:
        if (screen, label) in seen:
            continue
        seen.add((screen, label))
        outcome, why = press_once(pristine, screen, label)
        final.append((screen, label, outcome, why))
    return final


def main() -> int:
    pristine = Path("/tmp/writable-inventory-pristine")
    if pristine.exists():
        shutil.rmtree(pristine)
    pristine.mkdir(parents=True)
    build_pristine(pristine)
    final = inventory(pristine)
    print("| الشاشة | الزرّ | الحالة | ما قيل أو ما وقع |")
    print("|---|---|---|---|")
    for screen, label, outcome, why in final:
        print(f"| {screen} | {label[:38]} | {outcome} | {why} |")
    counts: dict[str, int] = {}
    for row in final:
        counts[row[2]] = counts.get(row[2], 0) + 1
    print("\nالمجموع:", len(final), counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
