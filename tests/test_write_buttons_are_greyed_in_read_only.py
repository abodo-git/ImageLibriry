"""أزرار الكتابة تُعطّل في «للعرض فقط»: تُعطّل، لا تُضغط ثم تُرفض.

المنع في النواة كان قائماً (كل كاتب يرفض بجملة عربية)، وMain طلب إكماله:
«عطّل الأفعال التي تكتب بدل أن تدعها تفشل واحدة واحدة». زرّ يُضغط ثم يُرفض
يبدو عطلاً؛ وزرّ معطّل بتلميحه يبدو حالاً.

والحارس هنا **يضغط** لا يقرأ الشيفرة: الضغط هو ما يفصل التنقّل من الكتابة
(قياس 01:42: الرسم البياني داخل الصنف قال إن `_on_card_click` «يبلغ»
`delete_category`، وهو مجرد فتح صورة). ويطلب شيئين معاً: الزرّ **معطّل**،
ولا يقول البرنامج بعده «لا يُحفظ تغيير» - لأن زرّاً يرفض بصمت يمرّ من اختبار
يسأل «هل وقع شيء؟» فقط.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import READ_ONLY_WHY, walk_controls


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, *, read_only: bool) -> Library:
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    for index in (1, 2, 3):
        Image.new("RGB", (120, 90), (index * 50, 20, 30)).save(folder / f"p{index}.jpg")
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.close()
    if read_only:
        for path in root.glob("library.db*"):
            os.chmod(path, 0o444)
    return Library(root=root, scan_now=False)


def build(root: Path, *, read_only: bool):
    library = make_library(root, read_only=read_only)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    app.show_library()
    return app, page, library


def buttons_by_label(root_control) -> dict[str, ft.Control]:
    """كل زرّ بنصّه، أيّاً كان صنفه: FilledButton وOutlinedButton وTextButton."""
    found: dict[str, ft.Control] = {}
    for control in walk_controls(root_control):
        for attr in ("content", "text"):
            label = getattr(control, attr, None)
            if isinstance(label, str) and hasattr(control, "on_click"):
                found.setdefault(label, control)
                break
    return found


def unlock(root: Path) -> None:
    for path in root.glob("library.db*"):
        with contextlib.suppress(OSError):  # ويندوز لا يمنع الكتابة بهذه الطريقة
            os.chmod(path, 0o644)


WRITE_LABELS = ("إضافة صورة", "إضافة مجلد")


def test_the_library_screen_greys_out_its_writers(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        assert library.read_only is True
        found = buttons_by_label(app.root)
        missing = [label for label in WRITE_LABELS if label not in found]
        assert not missing, f"أزرار لم تُوجد في الشجرة: {missing} من {sorted(found)}"
        for label in WRITE_LABELS:
            assert found[label].disabled is True, f"«{label}» ما زال يُضغط"
            assert found[label].tooltip == READ_ONLY_WHY, label
    finally:
        library.close()
        unlock(root)


def select_all(app, library) -> None:
    app.selected = {entry.rel_path: entry for entry in library.all_entries()}
    app.select_mode = True


def test_the_action_bar_greys_out_its_writers(tmp_path: Path) -> None:
    """شريط أفعال التحديد: تدوير ونقل وحذف وتصحيح التاريخ."""
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        select_all(app, library)
        app.show_library()
        found = buttons_by_label(app.root)
        bar = ("تدوير", "قص", "نقل إلى تصنيف", "صحّح التاريخ", "حذف")
        missing = [label for label in bar if label not in found]
        assert not missing, f"غير موجود: {missing} من {sorted(found)}"
        for label in bar:
            assert found[label].disabled is True, f"«{label}» ما زال يُضغط"
        # تصدير الدفعة يكتب إلى مجلد يختاره المستخدم، خارج المكتبة: يبقى مفعّلاً.
        assert found["تصدير"].disabled is False, "«تصدير» عُطّل وهو لا يكتب في المكتبة"
    finally:
        library.close()
        unlock(root)


def test_the_same_buttons_stay_live_on_a_writable_library(tmp_path: Path) -> None:
    """التعطيل حال لا صفة: المكتبة القابلة للكتابة أزرارها تعمل كما كانت."""
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=False)
    try:
        select_all(app, library)
        app.show_library()
        found = buttons_by_label(app.root)
        for label in (*WRITE_LABELS, "تدوير", "حذف", "نقل إلى تصنيف"):
            assert label in found, sorted(found)
            assert found[label].disabled is False, f"«{label}» عُطّل بلا سبب"
    finally:
        library.close()


def test_a_greyed_button_is_a_writer_and_not_a_navigator(tmp_path: Path) -> None:
    """الضغط يثبت أنه كاتب: لو نُفّذ لقال «للعرض فقط»، فهو يستحق التعطيل.

    وهذا هو الفصل الذي لم تقدر عليه الشيفرة الساكنة: الفعل هنا يقع، والنتيجة
    تُقرأ من الرسالة.
    """
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        app.selected = {entry.rel_path: entry for entry in library.all_entries()}
        app.select_mode = True
        app._batch_rotate(None)
        said = " ".join(
            getattr(control, "value", "") or ""
            for dialog in page.dialogs
            for control in walk_controls(dialog)
        )
        assert "للعرض فقط" in said, said
    finally:
        library.close()
        unlock(root)


# -- التعطيل يُرى: قياس من البكسلات ------------------------------------


def pixel_tools_present() -> bool:
    return all(
        shutil.which(name) for name in ("Xvfb", "xfwm4", "xdotool", "xwininfo", "xwd", "ffmpeg")
    )


def shoot(destination: Path, mode: str) -> Path:
    """صورة للشاشة على مكتبة بالحالة المطلوبة، بالأداة التي تُشغّل البرنامج."""
    script = Path(__file__).resolve().parent.parent / "tools" / "shot_read_only.sh"
    result = subprocess.run(
        [str(script), str(destination), mode, "1200", "850"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "SHOT" in result.stdout, result.stdout + result.stderr
    return destination


def orange_box(path: Path):
    """حدود الزرّ البرتقالي في الصورة القابلة للكتابة: موضعه هو نفسه في الحالتين."""
    image = Image.open(path).convert("RGB")
    pixels = image.load()
    xs: list[int] = []
    ys: list[int] = []
    for y in range(0, 140):
        for x in range(0, image.width):
            r, g, b = pixels[x, y]
            if r > 200 and 110 < g < 190 and b < 80:
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def mean_colour(path: Path, box) -> tuple[float, float, float]:
    raw = Image.open(path).convert("RGB").crop(box).tobytes()
    channels = [raw[i] for i in range(len(raw))]
    count = len(channels) / 3
    return (
        sum(channels[0::3]) / count,
        sum(channels[1::3]) / count,
        sum(channels[2::3]) / count,
    )


@pytest.mark.skipif(
    sys.platform.startswith("win") or not pixel_tools_present(),
    reason="لا شاشة ولا أدوات التقاط هنا: التعطيل المرئي غير مقيس في هذه البيئة",
)
def test_the_disabled_button_looks_disabled_in_pixels(tmp_path: Path) -> None:
    """`disabled` في الشجرة لا تغيّر بكسلًا. الحارس يقيس ما يراه صاحب المكتبة.

    قيس قبل الإصلاح (01:49): «إضافة صورة» برتقالي (231، 151، 15) في الحالتين،
    أي زرّ لا يعمل وهو أبرز شيء على الشاشة. وبعد الشفافية صار (105، 90، 81):
    فرق 84 لكل قناة. والحارس يطلب فرقاً يراه الناس (25 فأكثر)، لا علماً مضبوطاً.
    """
    writable = shoot(tmp_path / "writable.png", "writable")
    readonly = shoot(tmp_path / "readonly.png", "readonly")
    box = orange_box(writable)
    assert box is not None, "لم يُوجد الزرّ البرتقالي في الصورة القابلة للكتابة"
    before = mean_colour(writable, box)
    after = mean_colour(readonly, box)
    delta = sum(abs(a - b) for a, b in zip(before, after, strict=True)) / 3
    assert delta >= 25, (
        f"الزرّ المعطّل لا يبدو معطّلاً: قبل {before}، بعد {after}، فرق {delta:.1f}"
    )


def test_the_detail_screen_greys_out_its_writers(tmp_path: Path) -> None:
    """شاشة التفاصيل: حذف، إعادة تسمية، نقل، ربط كتكرار، صحّح التاريخ، قصّ.

    قيس (02:01): كانت **كلها مفعّلة** في «للعرض فقط»، لأن معالجاتها محلية
    (closure) لا دوال في الصنف، فلم تكن في قائمة الكتّاب فلم يُعطّل منها شيء.
    """
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        app.show_detail(library.all_entries()[0])
        found = buttons_by_label(app.root)
        writers = ("حذف", "إعادة تسمية", "نقل إلى تصنيف", "ربط كتكرار",
                   "صحّح التاريخ", "قص المصغرة")
        missing = [label for label in writers if label not in found]
        assert not missing, f"غير موجود: {missing} من {sorted(found)}"
        for label in writers:
            assert found[label].disabled is True, f"«{label}» ما زال يُضغط"
        # «تصدير» يكتب بجوار الصورة (داخل المكتبة) فيُعطّل؛ و«تصدير إلى مجلد»
        # يكتب خارجها فيبقى مفعّلاً - الفرق الذي قاسه الجرد (02:09).
        assert found["تصدير"].disabled is True
        assert found["تصدير إلى مجلد"].disabled is False
    finally:
        library.close()
        unlock(root)


def test_the_crop_screen_is_refused_rather_than_opened_dead(tmp_path: Path) -> None:
    """القصّ لا يُفتح أصلاً في «للعرض فقط»: يرفض بجملة، ولا شاشة تُفتح وحفظها معطّل.

    قيس (02:02): `show_crop` يرفع «للعرض فقط» قبل أن يرسم - لأنه يحسب بصمات
    الألوان في الفهرس. فالزرّ «قص المصغرة» معطّل في التفاصيل (أعلاه)، ومن
    نادى الشاشة مباشرة يُقال له السبب، ولا تبقى شاشة مفتوحة بلا مخرج.
    """
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        app.show_crop(library.all_entries()[0], return_to_detail=False)
        said = " ".join(
            getattr(control, "value", "") or ""
            for dialog in page.dialogs
            for control in walk_controls(dialog)
        )
        assert "للعرض فقط" in said, said
        found = buttons_by_label(app.root)
        assert "حفظ" not in found, "شاشة القصّ رُسمت في «للعرض فقط»"
    finally:
        library.close()
        unlock(root)


def test_the_trash_dialog_greys_out_emptying(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        app._show_trash_dialog()
        dialog = page.dialogs[-1]
        found = buttons_by_label(dialog)
        empty = [label for label in found if label.startswith("إفراغ السلة")]
        assert empty, sorted(found)
        assert found[empty[0]].disabled is True, f"«{empty[0]}» ما زال يُضغط"
    finally:
        library.close()
        unlock(root)


def test_no_button_writes_in_a_read_only_library(tmp_path: Path) -> None:
    """الجرد كلّه: يُضغط كل زرّ في كل شاشة، ولا كاتب يكتب.

    القائمة بالأسماء لا تكمل (قرار 92: ستة أزرار في التفاصيل بقيت مفعّلة لأن
    معالجاتها محلية). فالوحدة هي الأزرار: `tools/read_only_inventory.py` يبني
    كل شاشة على مكتبة للقراءة فقط، ويضغط كل زرّ في نسخة جديدة من المكتبة،
    ويقارن بصمة ملفاتها قبل الضغط وبعده.

    والخروج الوحيد المسموح: «ابنِ فهرساً جديداً» - هو الطريق المعلن للخروج من
    الحالة (يبني فهرساً جديداً فوق الصور نفسها)، فيكتب بقصد.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import read_only_inventory as inventory

    rows = inventory.inventory(tmp_path / "lib")
    assert len(rows) >= 30, f"الجرد صغير: {len(rows)}"
    disabled = [row for row in rows if row[2] == "disabled"]
    assert len(disabled) >= 10, f"أزرار معطّلة قليلة: {len(disabled)}"
    writers = [row for row in rows if row[2] == "writes"]
    allowed = {"ابنِ فهرساً جديداً"}
    unexpected = [row for row in writers if row[1] not in allowed]
    assert not unexpected, f"أزرار تكتب في «للعرض فقط»: {unexpected}"


def test_exporting_next_to_the_photo_is_refused_in_read_only(tmp_path: Path) -> None:
    """التصدير بلا مجلد يكتب داخل المكتبة: يُرفض، ولا يُكتب ملف.

    قيس (02:09) في الجرد: «تصدير» في شاشة التفاصيل كتب `p1-edited.jpg` في
    مجلد المكتبة وهو «للعرض فقط»، ولم يقل شيئاً. والتصدير إلى مجلد مختار
    يبقى مباحاً لأنه يكتب خارج المكتبة.
    """
    root = tmp_path / "lib"
    app, page, library = build(root, read_only=True)
    try:
        entry = library.all_entries()[0]
        before = sorted(path.name for path in root.rglob("*") if path.is_file())
        with pytest.raises(Exception) as caught:  # noqa: B017 - النوع في الرسالة
            library.export_entry(entry, None)
        assert "للعرض فقط" in str(caught.value), caught.value
        after = sorted(path.name for path in root.rglob("*") if path.is_file())
        assert after == before, "كُتب ملف في مكتبة للعرض فقط"
    finally:
        library.close()
        unlock(root)
