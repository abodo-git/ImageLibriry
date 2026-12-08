"""قاعدة: «تشبهها في اللون» قسمه وحده، لا يُحدَّد ولا يُربط بنفسه، والرقم
الذي يفصله عن «مكررة» ظاهر ويغيّره المستخدم.

الخطر الذي يُقاس هنا: صورة قريبة في اللون ليست نسخة. لو ظهرت في قسم
التكرارات أو بمربع اختيار في نافذة الربط، صار بإمكان ضغطة واحدة أن تربط
صورتين مختلفتين كتكرار - وهذا ما يجعل «يشبه» و«نسخة» صفاً واحداً.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image, ImageDraw
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def painted(path: Path, colour: tuple[int, int, int], size=(320, 240)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (250, 250, 248))
    ImageDraw.Draw(image).rectangle([0, 0, size[0] // 2, size[1]], fill=colour)
    image.save(path, quality=92)
    return path


def library_with_twin(tmp_path: Path) -> Library:
    data = tmp_path / "lib" / "Data" / "d"
    original = painted(data / "2026-09-01_101010.jpg", (30, 90, 160))
    with Image.open(original) as image:
        image.resize((260, 195)).save(data / "2026-09-01_101011.jpg", quality=55)
    painted(data / "2026-09-02_101010.jpg", (200, 60, 40))
    library = Library(root=tmp_path / "lib", scan_now=False)
    library.scan()
    # المصغرات تُصنع هنا لا في عامل الخلفية: البصمة تصل معها، ولو تركنا
    # العامل لصار القسم «لم تُحسب بعد» أو «أقرب الصور» حسب توقيت الجهاز.
    while library.fill_missing_thumbs(50):
        pass
    return library


def open_app(library: Library):
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return app, page


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attribute in ("content", "controls"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def find_all(control, kind) -> list:
    found: list = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, kind):
            found.append(node)
        for attribute in ("content", "controls"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def entry_of(library: Library, rel_path: str):
    return next(item for item in library.all_entries() if item.rel_path == rel_path)


def test_the_detail_window_shows_similar_photos_in_their_own_section(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with_twin(tmp_path)
    app, _page = open_app(library)
    try:
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        app.show_detail(entry)
        said = texts(app.root.content)
        assert any("أقرب الصور لوناً" in line for line in said), said
        assert any("البصمة الكاملة" in line for line in said), said
        # والقسم الآخر (المكررة المحققة) لا يظهر إلا لمن رُبط فعلاً
        assert not any("صور مكررة مرتبطة" in line for line in said), said
    finally:
        app.thumbs.stop()
        library.close()


def test_the_slider_decides_what_counts_as_close(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with_twin(tmp_path)
    app, _page = open_app(library)
    try:
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        app.show_detail(entry)
        assert any("البصمة الكاملة" in line for line in texts(app.root.content))

        # الرقم مرئي تحت كل صورة لا في تلميح: القائمة ترتيب يقيسه المستخدم.
        numbers = [line for line in texts(app.root.content) if re.fullmatch(r"\d+\.\d", line)]
        assert numbers, "لا رقم مسافة ظاهراً"

        app._set_colour_threshold(SimpleNamespace(control=SimpleNamespace(value=1.0)))
        said = texts(app.root.content)
        # صفر مجرّد يُقرأ عطلاً؛ السطر يسمّي الحد فيُقرأ قياساً.
        assert any("لا صورة داخل 1" in line for line in said), said
        assert not any("أقرب الصور لوناً (0" in line for line in said), said

        app._set_colour_threshold(SimpleNamespace(control=SimpleNamespace(value=10.0)))
        assert any("أقرب الصور لوناً" in line for line in texts(app.root.content))
    finally:
        app.thumbs.stop()
        library.close()


def test_a_photo_without_a_signature_says_so_instead_of_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with_twin(tmp_path)
    app, _page = open_app(library)
    try:
        # عامل المصغرات يوقف أولاً: البصمة تصل الآن مع المصغرة، فلو عمل
        # أثناء الاختبار لملأ ما نُفرغه بعده وكأن الحالة لم تُفرَّغ.
        app.thumbs.stop()
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        library.conn.execute(
            "UPDATE items SET colour = NULL WHERE rel_path = ?", (entry.rel_path,)
        )
        library.conn.commit()
        app.show_detail(entry)
        said = texts(app.root.content)
        assert any("لم تُحسب بصمة هذه الصورة بعد" in line for line in said), said
    finally:
        app.thumbs.stop()
        library.close()


def test_the_link_window_shows_similar_photos_without_a_checkbox(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with_twin(tmp_path)
    app, page = open_app(library)
    try:
        entry = entry_of(library, "d/2026-09-01_101010.jpg")
        app.show_detail(entry)
        app._open_link_dialog(entry)
        dialog = page.dialogs[-1]
        said = texts(dialog)
        assert any("أقرب الصور لوناً" in line for line in said), said
        assert any("البصمة الكاملة" in line for line in said), said
        # المربعات في النافذة بعدد الصور الأخرى فقط: قسم التشابه لا يضيف واحداً
        boxes = find_all(dialog, ft.Checkbox)
        assert len(boxes) == len(library.all_entries()) - 1, len(boxes)
        assert all(box.value is False for box in boxes), "شيء مُحدَّد مسبقاً"
    finally:
        app.thumbs.stop()
        library.close()
