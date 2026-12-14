"""قاعدة: فلتر «بلا مصغرة» يقول الحقيقة عن القرص، ولا يخفي ما وُجد ليكشفه.

الشرط الصادق هو الملف على القرص لا عمود ``thumb``: العمود قد يقول مصغرة وقد
حُذفت من الكاش، وهي الحالة التي يبحث عنها المستخدم بعينه.

وصفّ في ``thumb_failures`` يعني صورة تعذّرت مصغرتها. لو بقي لها ملف قديم
لظهرت سليمة واختفت من الفلتر - وذلك هو العيب الذي وُجد الفلتر ليكشفه، فلا
يجوز أن يكرّره هو نفسه.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, card_path_of


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_three(tmp_path: Path) -> Library:
    data = tmp_path / "Data" / "d"
    data.mkdir(parents=True, exist_ok=True)
    for index, colour in enumerate([(30, 90, 160), (200, 70, 40), (60, 160, 70)]):
        Image.new("RGB", (240, 180), colour).save(
            data / f"2026-09-0{index + 1}_101010.jpg", quality=90
        )
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def test_a_photo_whose_thumbnail_file_is_gone_appears(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        gone = "d/2026-09-02_101010.jpg"
        thumb = library.thumbnail_path_for(gone)
        assert thumb.exists()
        thumb.unlink()
        paths = library.paths_without_thumbnail()
        assert paths == [gone], paths
    finally:
        library.close()


def test_a_recorded_failure_appears_even_when_a_stale_file_remains(
    tmp_path: Path,
) -> None:
    """العيب الذي وُجد الفلتر ليكشفه: فشل مسجَّل وملف قديم باقٍ."""
    library = library_with_three(tmp_path)
    try:
        failed = "d/2026-09-03_101010.jpg"
        assert library.thumbnail_path_for(failed).exists(), "الملف القديم باقٍ"
        library.record_thumb_failure(failed, "cannot identify image file")
        assert library.paths_without_thumbnail() == [failed]
    finally:
        library.close()


def test_a_healthy_photo_never_appears(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        assert library.paths_without_thumbnail() == []
    finally:
        library.close()


def test_the_filter_shows_only_those_photos_with_its_count(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        gone = "d/2026-09-01_101010.jpg"
        library.thumbnail_path_for(gone).unlink()
        app.show_library()

        # الرسم يقرأ آخر رقم معروف، والقياس على القرص يقع عند تفعيل الشريحة
        # (core.paths_without_thumbnail: مقايضة مكتوبة). فالحكم هنا بعد التفعيل.
        event = SimpleNamespace(control=SimpleNamespace(value=True, label=""))
        app._on_toggle_no_thumb(event)
        assert app._no_thumb_label() == "بلا مصغرة (صورة واحدة)"
        assert app.no_thumb_only is True
        assert len(app.grid.controls) == 1, "الفلتر لم يُبقِ إلا الناقصة"
        assert "بلا مصغرة" in app.count_text.value
        assert "صورة واحدة" in app.count_text.value
    finally:
        app.thumbs.stop()
        library.close()


def test_the_list_follows_the_disk_after_the_thumbnail_is_made(
    tmp_path: Path,
) -> None:
    """بعد صنع المصغرة تخرج الصورة من الفلتر: العدّ يتبع القرص لا ذاكرة قديمة."""
    library = library_with_three(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        gone = "d/2026-09-02_101010.jpg"
        library.thumbnail_path_for(gone).unlink()
        # حذف ملف لا يكتب في الفهرس، فالرقم المخزَّن لا يراه: الحساب يُطلب
        # صراحةً (وهو على خيط في التطبيق، وعلى هذه الصفحة يجري فوراً)
        app._start_missing_thumbs_count()
        assert app._no_thumb_label() == "بلا مصغرة (صورة واحدة)"
        assert library.fill_missing_thumbs(10) == 0, "العمل الخلفي لا يمسح الشجرة"
        assert library.fill_missing_thumbs(10, include_vanished=True) == 1
        # والعدد يتبع القرص حين يُطلب حسابه من جديد
        app._start_missing_thumbs_count()
        assert app._no_thumb_label() == "بلا مصغرة (لا صور)"
    finally:
        app.thumbs.stop()
        library.close()


def walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attribute in ("content", "controls"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_a_card_never_points_at_a_missing_file(tmp_path: Path) -> None:
    """Flet يرفع استثناءً على مسار غير موجود، فيسقط التطبيق لا البطاقة.

    قيس في التطبيق الحقيقي: حذف ملف مصغرة من الكاش أسقط الشاشة كلها
    برسالة Errno 2 من Flet. فالبطاقة تسأل عن الملف قبل أن تسلّمه.
    """
    library = library_with_three(tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        gone = "d/2026-09-01_101010.jpg"
        thumb = library.thumbnail_path_for(gone)
        thumb.unlink()
        card = card_path_of(thumb)
        if card is not None:
            card.unlink(missing_ok=True)
        entry = library.entries[gone]
        control = app._card(entry)
        sources = [
            node.image.src
            for node in walk(control)
            if isinstance(node, ft.Container) and node.image is not None
        ]
        assert sources, "بطاقة بلا صورة"
        for source in sources:
            assert Path(str(source)).exists(), f"مسار غير موجود: {source}"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_failed_thumbnail_still_shows_the_photo(tmp_path: Path) -> None:
    """صورة تعذّرت مصغرتها صورة سليمة: تُعرض، والكلمة وحدها تحمل الخبر.

    كانت البطاقة تُرسم إطاراً محايداً بعلامة صورة تالفة، فتقول عن صورة
    جيدة إنها تالفة. الصورة تُعرض الآن، والشرح كلمة في شارة.
    """
    library = library_with_three(tmp_path)
    failed = "d/2026-09-03_101010.jpg"
    library.record_thumb_failure(failed, "cannot identify image file")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    _entry, media, _badge = instance._card_slots[failed]
    assert media.image is not None, "البطاقة لا تعرض الصورة"
    assert Path(media.image.src).exists(), media.image.src
    said = " ".join(
        str(node.value)
        for node in walk(instance.root.content)
        if isinstance(node, ft.Text)
    )
    assert "المصغرة تعذّرت" in said


def test_a_row_without_a_thumbnail_file_but_with_a_rebuilt_card_says_why(
    tmp_path: Path,
) -> None:
    """الصف موجود في القائمة لأن المصغرة غائبة، فيقول ذلك ولو عرض بطاقة.

    قيس في نافذة حقيقية: صورة حُذفت مصغرتها وبطاقتها أعاد العامل بناء
    البطاقة، فعُرضت الصورة بلا شارة ولا سبب - صف في قائمة «بلا مصغرة» لا
    يقول لماذا هو فيها.
    """
    library = library_with_three(tmp_path)
    rel = "d/2026-09-02_101010.jpg"
    thumb = library.thumbnail_path_for(rel)
    thumb.unlink()
    assert library.paths_without_thumbnail() == [rel]

    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    _entry, _media, badge = instance._card_slots[rel]
    assert badge is not None, "صف بلا مصغرة بلا شارة"
    said = " ".join(
        str(node.value)
        for node in walk(badge)
        if isinstance(node, ft.Text)
    )
    assert "بدون مصغرة" in said
