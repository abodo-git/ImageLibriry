"""قاعدة: معاينة الصورة تُبنى في الخلف، وما يُعرض في الأثناء يقول ما هو.

قيست العلّة قبل الإصلاح: show_detail تبني المعاينة على خيط الواجهة -
164ms لصورة 12 ميغابكسل، و241ms لـ24، و404ms لـ48 - والصورة السابقة ما زالت
على الشاشة بلا كلمة تقول إن هناك صورة قادمة.

الآن: موجودة تُعرض فوراً؛ غائبة تُعرض مصغّرة مع إعلان صريح أنها مؤقتة، وتُبنى
الكاملة على خيط عمل، ثم تُرسم الصورة الحقيقية. ومن فتح صورة أخرى في الأثناء
لا تُستبدل صورته بمعاينة الصورة السابقة.
"""

from __future__ import annotations

import threading
from pathlib import Path

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage
from test_windows_paths import contains_file

import main as app_module
from core import Library

BUILDING_NOTE = "تُجهَّز المعاينة الكاملة"


def make_image(path: Path, color=(30, 60, 90), size=(640, 480)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def images_of(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Image):
            found.append(node.src)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def texts_of(control) -> str:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " | ".join(found)


class DeferredPage(FakePage):
    """صفحة تحتفظ بالعمل الخلفي حتى يُطلب تنفيذه."""

    def __init__(self) -> None:
        super().__init__()
        self.pending: list = []

    def run_thread(self, handler, *args, **kwargs):
        self.pending.append(lambda: handler(*args, **kwargs))

    def run_pending(self) -> None:
        while self.pending:
            self.pending.pop(0)()


class ThreadedPage(FakePage):
    """صفحة تنفّذ العمل في خيط حقيقي، لنفحص الخيط الذي يبني."""

    def run_thread(self, handler, *args, **kwargs):
        thread = threading.Thread(target=handler, name="preview-worker")
        thread.start()
        thread.join()


def two_photos(tmp_path: Path) -> Library:
    make_image(tmp_path / "Data" / "d" / "2026-04-01_090000.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-04-02_090000.jpg", color=(90, 30, 30))
    return Library(root=tmp_path, scan_now=True)


def open_app(library: Library, page):
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.show_library()
    return instance


def test_a_cached_preview_is_shown_without_any_background_work(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = two_photos(tmp_path)
    page = DeferredPage()
    instance = open_app(library, page)
    try:
        entry = library.all_entries()[0]
        expected = library.preview_path(entry)  # يبنيها الآن
        builds: list[str] = []
        real = library.preview_path

        def watched(e, *args, **kwargs):
            builds.append(e.rel_path)
            return real(e, *args, **kwargs)

        library.preview_path = watched  # type: ignore[method-assign]
        instance.show_detail(entry)

        assert contains_file(images_of(instance.root.content), expected)
        assert BUILDING_NOTE not in texts_of(instance.root.content)
        # الادعاء: لا يُطلب بناء معاينة. pending على مستوى الصفحة كلها تسجّل
        # أيضاً ما يطلبه خيط المصغرات، فكانت تفشل أحياناً بلا علاقة بالمعاينة.
        assert builds == []
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_missing_preview_shows_a_stated_stand_in_then_the_real_one(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = two_photos(tmp_path)
    page = DeferredPage()
    instance = open_app(library, page)
    try:
        entry = library.all_entries()[0]
        library.clear_previews()

        instance.show_detail(entry)
        # ما يُعرض ليس الصورة الحقيقية، والكلمة تقول ذلك
        assert BUILDING_NOTE in texts_of(instance.root.content)
        assert page.pending, "لم يُطلب بناء المعاينة في الخلف"

        page.run_pending()
        said = texts_of(instance.root.content)
        assert BUILDING_NOTE not in said
        assert contains_file(images_of(instance.root.content), library.preview_path(entry))
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_preview_is_built_off_the_ui_thread(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = two_photos(tmp_path)
    page = ThreadedPage()
    instance = open_app(library, page)
    try:
        entry = library.all_entries()[0]
        library.clear_previews()
        threads: list[str] = []
        real = library.preview_path

        def watched(e, *args, **kwargs):
            threads.append(threading.current_thread().name)
            return real(e, *args, **kwargs)

        library.preview_path = watched  # type: ignore[method-assign]
        instance.show_detail(entry)

        assert threads == ["preview-worker"], threads
        assert threading.main_thread().name not in threads
        assert BUILDING_NOTE not in texts_of(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_late_preview_does_not_replace_another_photo(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = two_photos(tmp_path)
    page = DeferredPage()
    instance = open_app(library, page)
    try:
        first, second = library.all_entries()
        library.clear_previews()

        instance.show_detail(first)
        instance.show_detail(second)
        assert instance.current is second

        page.run_pending()  # معاينة الأولى تكتمل بعد فتح الثانية
        assert instance.current is second
        assert contains_file(
            images_of(instance.root.content), library.preview_path(second)
        )
    finally:
        instance.thumbs.stop()
        library.close()
