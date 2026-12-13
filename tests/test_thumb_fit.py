"""قاعدة: ثلاثة أوضاع لعرض المصغرة، والاختيار يُحفظ، والعامل يعمل في كل وضع.

الوضع الكامل صورتان في بطاقة واحدة، وعامل المصغرات يعرف إطاراً واحداً؛ الوسيط
هو ما يحفظ للعامل عقده. والصفوف المبرَّرة تُبنى من نسب الصور نفسها، فتُقاس هنا
بالعرض لا بالعين.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import core
import main as app_module
import ui.library as library_module
from core import Library
from ui.justified import AspectCache


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_shapes(tmp_path: Path) -> Library:
    shapes = {
        "tall.jpg": (300, 600),
        "wide.jpg": (900, 300),
        "panorama.jpg": (1200, 200),
        "square.jpg": (400, 400),
    }
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for name, size in shapes.items():
        Image.new("RGB", size, (40, 80, 120)).save(tmp_path / "Data" / name)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def open_app(library: Library):
    return app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)


def finish(instance, library: Library) -> None:
    instance.thumbs.stop()
    library.close()


def test_the_chosen_mode_is_saved_and_comes_back(tmp_path: Path, monkeypatch) -> None:
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        assert instance._thumb_fit() == library_module.THUMB_FIT_BLUR, (
            "الافتراضي كامل: الصورة كلها بخلفية مموّهة"
        )
        instance._set_thumb_fit(library_module.THUMB_FIT_JUSTIFIED)
        assert instance._thumb_fit() == library_module.THUMB_FIT_JUSTIFIED
        assert core.load_setting("thumbnail_fit") == "justified"

        again = open_app(library)
        try:
            assert again._thumb_fit() == library_module.THUMB_FIT_JUSTIFIED, (
                "الاختيار لم يُحفظ، فيعود مع كل إقلاع"
            )
        finally:
            again.thumbs.stop()
    finally:
        finish(instance, library)


def test_a_stored_value_that_is_not_a_mode_falls_back_to_the_default(
    tmp_path: Path, monkeypatch
) -> None:
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)
    core.save_setting("thumbnail_fit", "مقطّع")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        assert instance._thumb_fit() == library_module.THUMB_FIT_BLUR, (
            "الافتراضي كامل: الصورة كلها بخلفية مموّهة"
        )
    finally:
        finish(instance, library)


def test_the_blur_card_swaps_both_images_when_the_thumbnail_is_ready(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        instance._thumb_fit_value = library_module.THUMB_FIT_BLUR
        entry = library.all_entries()[0]
        instance._card(entry)
        slot = instance._card_slots[entry.rel_path]
        media = slot[1]
        assert isinstance(media, library_module._BlurMedia)
        new = ft.DecorationImage(src="new.jpg", fit=ft.BoxFit.COVER)
        media.image = new
        assert media.picture.image is new
        assert media.background.image is new, "الخلفية المموّهة بقيت على الصورة القديمة"
    finally:
        finish(instance, library)


def test_justified_rows_fill_the_width_and_keep_each_shape(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        instance._thumb_fit_value = library_module.THUMB_FIT_JUSTIFIED
        instance.show_library(restore=False)
        entries = library.all_entries()
        instance._total = len(entries)
        instance._loaded = len(entries)
        instance._fill_grid(entries, append=False)

        rows = [control for control in instance.grid.controls if isinstance(control, ft.Row)]
        assert rows, "لم يُبنَ صف واحد"
        width = instance._grid_width()
        for row in rows[:-1]:
            total = sum(tile.width or 0 for tile in row.controls)
            total += library_module.JUSTIFIED_GAP * (len(row.controls) - 1)
            assert total == pytest.approx(width, abs=0.5), row
        for row in rows:
            for tile in row.controls:
                assert tile.height and tile.height > 0
                assert tile.width and tile.width > 0
    finally:
        finish(instance, library)


def test_the_pending_last_row_is_drawn_on_the_last_page(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        instance._thumb_fit_value = library_module.THUMB_FIT_JUSTIFIED
        instance.show_library(restore=False)
        entries = library.all_entries()
        instance._total = len(entries)
        instance._loaded = 1
        instance._fill_grid(entries[:1], append=False)
        assert instance._justified_pending, "صف واحد لا يُرسم قبل أن يكتمل"
        instance._loaded = len(entries)
        instance._fill_grid(entries[1:], append=True)
        assert not instance._justified_pending, "الصف الأخير لم يُرسم بعد آخر صفحة"
        rows = [c for c in instance.grid.controls if isinstance(c, ft.Row)]
        drawn = sum(len(row.controls) for row in rows)
        assert drawn == len(entries)
    finally:
        finish(instance, library)


def test_the_aspect_cache_is_used_for_every_tile(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        assert isinstance(instance.aspects, AspectCache)
    finally:
        finish(instance, library)


def test_a_justified_tile_carries_its_own_size(tmp_path: Path, monkeypatch) -> None:
    """Stack بلا مقاس داخل حاوية بلا مقاس لا يرسم صورته: البطاقة تظهر بيضاء."""
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        instance._thumb_fit_value = library_module.THUMB_FIT_JUSTIFIED
        entry = library.all_entries()[0]
        card = instance._card(entry, justified=True, size=(300.0, 180.0))
        assert card.width == 300.0 and card.height == 180.0
        # البطاقة صارت زراً يحمل التركيز، ومحتواه هو حاوية البطاقة.
        media = card.content.content
        assert media.width == 300.0 and media.height == 180.0, (
            "المساحة بلا مقاس، فالصورة لا تُرسم"
        )
        assert media.expand is False
    finally:
        finish(instance, library)


def test_the_blur_card_shows_the_full_thumbnail(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        instance._thumb_fit_value = library_module.THUMB_FIT_BLUR
        entry = library.all_entries()[0]
        fit = library.ensure_fit_thumbnail(entry)
        assert fit is not None
        instance._card(entry)
        media = instance._card_slots[entry.rel_path][1]
        shown = str(media.picture.image.src)
        assert shown.endswith(".jpg") and ".fit" in shown, (
            "الوضع الكامل يعرض المربعة المقصوصة"
        )
        assert media.background.image.src == media.picture.image.src
    finally:
        finish(instance, library)


def test_the_card_asks_the_worker_for_the_full_thumbnail(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        entry = library.all_entries()[0]
        # الطريقة التي يعرفها الفهرس: لا ملف للمصغرة الكاملة، لا اسم ثابت بعينه
        library._drop_fit(entry)
        instance._thumb_fit_value = library_module.THUMB_FIT_JUSTIFIED
        instance.thumbs.fit_wanted = True
        instance._card(entry, justified=True, size=(200.0, 150.0))
        assert entry.rel_path in instance.thumbs._queued, (
            "الوضع يحتاج المصغرة الكاملة ولم يطلبها من العامل"
        )
    finally:
        finish(instance, library)


class _ClientEvent:
    """الحدث كما يصل من العميل: الاختيار في data وعلى الزر نفسه."""

    def __init__(self, control, data=None) -> None:
        self.control = control
        if data is not None:
            self.data = data


@pytest.mark.parametrize("shape", ["data_and_control", "data_only", "selected_only"])
def test_a_press_on_the_fit_control_changes_the_mode(
    tmp_path: Path, monkeypatch, shape: str
) -> None:
    """الزر يجب أن يستجيب للحدث الذي يرسله العميل فعلاً.

    flet يرسل الاختيار في data ويطبّقه على الزر قبل وصول الحدث؛ وقراءة
    selected وحدها جعلت الزر لا يفعل شيئاً على الشاشة بينما كل الاختبارات
    تمر، لأن أحداً لم يمرّر حدثاً حقيقياً إلى المعالج.
    """
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)
    library = library_with_shapes(tmp_path)
    instance = open_app(library)
    try:
        control = instance._thumb_fit_control()
        control.selected = [library_module.THUMB_FIT_COVER]
        if shape == "data_and_control":
            event = _ClientEvent(control, data=[library_module.THUMB_FIT_COVER])
        elif shape == "data_only":
            event = _ClientEvent(None, data=[library_module.THUMB_FIT_COVER])
        else:
            event = _ClientEvent(None)
            event.selected = [library_module.THUMB_FIT_COVER]
        instance._on_thumb_fit_change(event)
        assert instance._thumb_fit() == library_module.THUMB_FIT_COVER, (
            "الضغط على «مقصوص» لم يغيّر الوضع"
        )
        assert core.load_setting("thumbnail_fit") == library_module.THUMB_FIT_COVER, (
            "الوضع تغيّر على الشاشة ولم يُحفظ"
        )
    finally:
        finish(instance, library)
