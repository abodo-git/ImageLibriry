"""اختبارات مسارات الواجهة: الحذف والتراجع، والسلة، وقفل النسخة الواحدة."""

from __future__ import annotations

import errno
import json
import sqlite3
import threading
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_crop_frame import drag

import core
import main as app_module
from core import GroupVerdict, Library, photo_count
from ui import library as library_module
from ui import settings as settings_module


class FakeWindow:
    width = 0
    height = 0
    min_width = 0
    min_height = 0

    def close(self) -> None:
        self.closed = True


class FakeServices:
    def __init__(self) -> None:
        self.registered: list[object] = []

    def register_service(self, service) -> None:
        self.registered.append(service)


class FakePage:
    """أقل صفحة تكفي لبناء العناصر وتتبّع الحوارات."""

    def __init__(self) -> None:
        self.title = ""
        # مقاس نافذة افتراضي، وتغيّره الاختبارات لفحص التخطيط
        self.width = 1200
        self.height = 850
        self.rtl = False
        self.padding = None
        self.bgcolor = None
        self.theme_mode = None
        self.window = FakeWindow()
        self.services = FakeServices()
        self.dialogs: list[ft.Control] = []
        self.added: ft.Control | None = None

    def add(self, control) -> None:
        self.added = control

    def update(self) -> None:
        pass

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None

    def run_thread(self, handler, *args, **kwargs):
        handler(*args, **kwargs)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """لا صفحة حقيقية هنا، فتحديث أي عنصر تحكم لا معنى له."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_image(path: Path, color=(30, 60, 90), size=(640, 400)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


@pytest.fixture
def app(tmp_path: Path):
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-05-02_101010.jpg", color=(90, 30, 30))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    yield instance, page, library
    instance.thumbs.stop()
    library.close()


def test_delete_moves_to_trash_and_undo_puts_it_back(app) -> None:
    instance, page, library = app
    entry = library.all_entries()[0]

    instance._delete_dialog(entry)
    confirm = [action for action in page.dialogs[-1].actions if isinstance(action, ft.FilledButton)]
    confirm[0].on_click(None)

    assert entry.status == "trashed"
    # مفتاح الصفّ صار مساره في السلة، فـentry.path يشير إلى الملف هناك:
    # المقيس أن الملف خرج من Data، لا أن الكائن لم يعد يشير إليه.
    assert entry.rel_path.startswith("Trash/")
    assert not (library.data_dir / "d" / "2026-05-02_101010.jpg").exists()
    assert library.count("trashed") == 1

    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar)
    assert snack.action == "تراجع"
    snack.on_action(None)

    assert entry.status == "ok"
    assert entry.path.exists()
    assert library.count("trashed") == 0


def test_purge_from_the_trash_dialog_deletes_for_good(app) -> None:
    instance, page, library = app
    entry = library.all_entries()[0]
    library.trash(entry)
    trashed_path = entry.path

    instance._trash_dialog()
    dialog = page.dialogs[-1]
    assert "السلة (1)" in dialog.title.value

    purge = [
        action
        for action in dialog.actions
        if isinstance(action, ft.FilledButton) and action is not None
    ]
    instance._purge_from_trash_dialog(entry)
    # صار يُسأل عنه كما يُسأل إفراغ السلة: النقرة الأولى تفتح تأكيداً باسم
    # الصورة، والحذف يقع بالثانية.
    confirm = page.dialogs[-1]
    assert isinstance(confirm, ft.AlertDialog) and confirm.title.value == "حذف نهائي"
    [
        action
        for action in confirm.actions
        if isinstance(action, ft.FilledButton)
    ][0].on_click(None)

    assert library.count("trashed") == 0
    assert not trashed_path.exists()
    assert all(item.rel_path != entry.rel_path for item in library.all_entries())
    assert purge  # الحوار يعرض زر الإفراغ


def test_main_refuses_a_second_window(tmp_path: Path, monkeypatch) -> None:
    page = FakePage()
    created: list[object] = []

    class BusyLock:
        def __init__(self, path: Path) -> None:
            self.path = path

        def acquire(self) -> bool:
            return False

        def release(self) -> None:
            pass

    monkeypatch.setattr(app_module, "SingleInstance", BusyLock)
    monkeypatch.setattr(
        app_module, "ImageLibraryApp", lambda *args, **kwargs: created.append(args)
    )

    app_module.main(page)

    assert created == []
    assert isinstance(page.dialogs[-1], ft.AlertDialog)
    assert page.dialogs[-1].title.value == "البرنامج يعمل بالفعل"


def test_the_dedupe_review_states_the_count_and_keeps_the_oldest(tmp_path: Path) -> None:
    from PIL import Image as PilImage

    source = tmp_path / "Data" / "d" / "2026-01-05_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    PilImage.effect_noise((400, 300), 64).convert("RGB").save(source, "JPEG", quality=95)
    copy_one = tmp_path / "Data" / "d" / "2026-04-05_101010.jpg"
    copy_two = tmp_path / "Data" / "d" / "2026-05-05_101010.jpg"
    copy_one.write_bytes(source.read_bytes())
    copy_two.write_bytes(source.read_bytes())

    library = Library(root=tmp_path)
    group = [
        "d/2026-01-05_101010.jpg",
        "d/2026-04-05_101010.jpg",
        "d/2026-05-05_101010.jpg",
    ]
    library.link_duplicates(group)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        results = {tuple(group): GroupVerdict(ok=True)}
        instance._show_dedupe_review(results)
        dialog = page.dialogs[-1]
        confirm = [a for a in dialog.actions if isinstance(a, ft.FilledButton)][0]
        assert "(2)" in confirm.content
        assert "السلة" in confirm.content

        rows = dialog.content.content.controls[1].controls
        keeper_line = rows[0].content.controls[0].value
        assert "الأقدم تاريخاً" in keeper_line
        assert library.entries.get("d/2026-01-05_101010.jpg").name in keeper_line

        confirm.on_click(None)

        assert library.count("trashed") == 2
        assert library.count("ok") == 1
        assert library.entries.get("d/2026-01-05_101010.jpg").path.exists()
        assert not copy_one.exists()
        assert not copy_two.exists()
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_group_whose_full_hash_differs_is_never_offered(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-01-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        group = ("d/2026-01-01_101010.jpg", "d/2026-01-02_101010.jpg")
        instance._show_dedupe_review(
            {group: GroupVerdict(ok=False, differing=list(group))}
        )
        dialog = page.dialogs[-1]
        assert dialog.title.value == "لا نسخ متطابقة"
        assert [a for a in dialog.actions if isinstance(a, ft.FilledButton)] == []
        assert library.count("trashed") == 0
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_group_that_could_not_be_read_is_not_called_no_duplicates(
    tmp_path: Path,
) -> None:
    """صورة تعذّرت قراءتها ليست "لا نسخ متطابقة": الحكم عليها لم يقع بعد."""
    make_image(tmp_path / "Data" / "d" / "2026-01-01_101010.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-01-02_101010.jpg", color=(40, 90, 40))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        group = ("d/2026-01-01_101010.jpg", "d/2026-01-02_101010.jpg")
        instance._show_dedupe_review(
            {group: GroupVerdict(ok=False, unreadable=list(group))}
        )
        dialog = page.dialogs[-1]
        assert dialog.title.value == "لم يكتمل التحقق"
        body = dialog.content.value
        assert "تعذّرت قراءة" in body
        assert library.entries.get(group[0]).name in body
        assert "لا نسخ متطابقة" not in body
        assert library.count("trashed") == 0
    finally:
        instance.thumbs.stop()
        library.close()


def test_emptying_the_trash_states_the_count_and_asks_twice(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-07-01_101010.jpg")
    make_image(tmp_path / "Data" / "d" / "2026-07-02_101010.jpg", color=(70, 10, 10))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        for entry in list(library.all_entries()):
            library.trash(entry)
        assert library.count("trashed") == 2

        instance._trash_dialog()
        empty_button = [a for a in page.dialogs[-1].actions if isinstance(a, ft.FilledButton)][0]
        assert "(2)" in empty_button.content

        empty_button.on_click(None)
        confirm_dialog = page.dialogs[-1]
        assert confirm_dialog.title.value == "حذف نهائي"
        assert photo_count(2) in confirm_dialog.content.value
        assert "لا يمكن التراجع" in confirm_dialog.content.value

        # الإلغاء يعيد السلة كما هي
        cancel = [a for a in confirm_dialog.actions if isinstance(a, ft.TextButton)][0]
        cancel.on_click(None)
        assert library.count("trashed") == 2

        instance._trash_dialog()
        empty_button = [a for a in page.dialogs[-1].actions if isinstance(a, ft.FilledButton)][0]
        empty_button.on_click(None)
        confirm = [a for a in page.dialogs[-1].actions if isinstance(a, ft.FilledButton)][0]
        assert "(2)" in confirm.content
        confirm.on_click(None)

        assert library.count("trashed") == 0
        assert library.all_entries() == []
    finally:
        instance.thumbs.stop()
        library.close()


def test_cropping_changes_the_card_the_grid_holds(
    tmp_path: Path, monkeypatch
) -> None:
    """الخطأ الذي رآه على جهازه: القص يُحفظ ويبقى القص القديم في الشبكة.

    الوضع يُثبَّت على المقصوص هنا: الاختبار عن تبديل البطاقة بعد القص، لا عن
    الوضع الافتراضي، وفي «كامل» تعرض الشبكة المصغرة الكاملة لا بطاقة القص.
    """
    monkeypatch.setattr(core, "settings_file", lambda: tmp_path / "settings.json")
    core.save_setting("thumbnail_fit", "cover")
    make_image(tmp_path / "Data" / "d" / "2026-08-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        # العامل الخلفي كاتبٌ ثانٍ لنفس الصف: يبني مصغرة وبطاقة في الخلفية.
        # هذا الاختبار عن إعادة بناء الشبكة بعد القص، لا عن العامل، وسباق
        # الاثنين هو ما جعله يسقط مرة على ويندوز ويمرّ في تشغيل آخر على
        # الشيفرة نفسها. أوقفه هنا ليبقى كاتب واحد.
        instance.thumbs.stop()
        instance.show_library()

        before_source = instance._card_slots[entry.rel_path][1].image.src
        before_card = entry.card_path
        assert before_source == str(before_card)

        library.make_thumbnail(entry, (0.25, 0.25, 0.75, 0.75))

        # المصغرة نفسها تغيّرت: مربع 600×600 أولاً، ثم قص 400×300
        assert entry.thumb_path is not None
        with Image.open(entry.thumb_path) as thumb_image:
            assert thumb_image.size == (400, 300)

        # البطاقة المشتقة من المصغرة الجديدة اختلفت، قبل أي إعادة بناء للشبكة
        assert entry.card_path is not None
        assert str(entry.card_path) != str(before_card)

        # ومحتواها من المصغرة الجديدة نفسها، لا من مصغرة سابقة: أبعادها تتبعها
        with Image.open(entry.card_path) as card_image:
            assert card_image.size == (320, 240)

        instance.show_library()

        after_source = instance._card_slots[entry.rel_path][1].image.src
        assert after_source != before_source, (
            "الشبكة أعادت البطاقة القديمة بعد القص:"
            f" before={before_source} after={after_source}"
            f" entry={entry.card_thumb} exists={Path(after_source).exists()}"
        )
        assert Path(after_source).exists()
        assert entry.card_path is not None
        assert str(entry.card_path) == after_source
        assert before_card is not None and not before_card.exists()
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_card_name_follows_the_content_not_the_clock(tmp_path: Path) -> None:
    """اسم البطاقة من المحتوى: طابع زمني واحد لا يجعل قصّين صورة واحدة.

    على ويندوز تُكتب مصغرتان داخل نبضة ساعة واحدة، فاسم مشتق من الوقت يعطي
    الاسم نفسه ويبقى القص القديم في الشبكة. هنا يُثبَّت الطابع الزمني عمداً
    قبل القص وبعده، والاسم يجب أن يتغيّر مع المحتوى وحده.
    """
    import os

    make_image(tmp_path / "Data" / "d" / "2026-08-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        pinned = 1_700_000_000
        os.utime(thumb, (pinned, pinned))
        before = entry.card_path
        assert before is not None

        library.make_thumbnail(entry, (0.25, 0.25, 0.75, 0.75))

        assert entry.thumb_path is not None
        os.utime(entry.thumb_path, (pinned, pinned))
        assert entry.card_path is not None
        assert str(entry.card_path) != str(before)
        assert not before.exists()
    finally:
        library.close()


def test_the_card_is_built_from_the_picture_in_hand_not_from_the_file(tmp_path: Path) -> None:
    """البطاقة من المصغرة التي في الذاكرة، لا من قراءة الملف بعد كتابته.

    على ويندوز أعادت قراءة الملف محتوى المصغرة السابقة، فاشتُقّت بطاقة قديمة
    من مصغرة جديدة. الاختبار يجعل ما في القرص وما في الذاكرة مختلفين عمداً.
    """
    make_image(tmp_path / "Data" / "d" / "2026-08-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        Image.new("RGB", (600, 600), (200, 30, 30)).save(thumb, "JPEG")
        in_hand = Image.new("RGB", (400, 300), (30, 30, 200))
        card = library._write_card(entry, thumb, in_hand)
        assert card is not None
        with Image.open(card) as image:
            picture = image.convert("RGB")
            assert picture.size == (320, 240)
            red, _green, blue = picture.getpixel((160, 120))
        assert blue > 150
        assert red < 100
    finally:
        library.close()


def test_two_pictures_on_one_timestamp_still_get_two_card_names(tmp_path: Path) -> None:
    """مصغرتان مختلفتان في الطابع الزمني نفسه: اسمان، لا اسم واحد.

    ويندوز يعطي كتابتين داخل نبضة ساعة واحدة الطابع نفسه، فاسم مشتق من الوقت
    يجعل قصّين صورة واحدة وتبقى الشبكة على القص القديم. هنا الطابع مثبَّت
    عمداً على القيمة نفسها في المرتين، والمحتوى وحده يفترق.
    """
    import os

    make_image(tmp_path / "Data" / "d" / "2026-08-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        pinned = 1_700_000_000

        os.utime(thumb, (pinned, pinned))
        first = library._write_card(entry, thumb, Image.new("RGB", (400, 300), (30, 30, 200)))
        assert first is not None
        with Image.open(first) as image:
            assert image.size == (320, 240)

        os.utime(thumb, (pinned, pinned))
        second = library._write_card(entry, thumb, Image.new("RGB", (300, 300), (30, 200, 30)))
        assert second is not None
        assert first.name != second.name
        with Image.open(second) as image:
            # البطاقة لا تكبّر: 300×300 تبقى 300×300
            assert image.size == (300, 300)
    finally:
        library.close()


def test_the_preview_follows_the_content_the_clock_cannot_see(tmp_path: Path) -> None:
    """الأصل تغيّر وطابعه الزمني لم يتغيّر: المعاينة تتبع المحتوى لا الوقت.

    قياس "المعاينة أحدث من الأصل" يعيد معاينة قديمة لصورة تغيّرت داخل نبضة
    ساعة واحدة، وهو ما يحدث على ويندوز عند الكتابة السريعة.
    """
    import os

    path = tmp_path / "Data" / "d" / "2026-08-03_101010.jpg"
    make_image(path, size=(800, 600), color=(200, 20, 20))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        first = library.preview_path(entry)
        with Image.open(first) as image:
            assert image.size == (800, 600)

        pinned = 1_700_000_000
        make_image(path, size=(400, 900), color=(10, 90, 200))
        os.utime(path, (pinned, pinned))
        # المعاينة الأولى طابعها أحدث من الأصل، وهو ما كان يخفي التغيير
        os.utime(first, (pinned + 60, pinned + 60))

        second = library.preview_path(entry)
        assert second != first
        with Image.open(second) as image:
            assert image.size == (400, 900)
        assert not first.exists()
    finally:
        library.close()


def test_the_disk_reread_action_is_visible_and_says_what_it_found(tmp_path: Path) -> None:
    """المخرج اليدوي من الحجم والتاريخ: زر بشرحه، ونتيجة تقول ما وجده.

    القياس الرخيص يكذب حين يتغيّر المحتوى ويبقى الحجم والطابع، فلابد أن يكون
    في الشريط طريق لا يفترض، وأن يقول ما وجده.
    """
    import os

    path = make_image(
        tmp_path / "Data" / "d" / "2026-08-06_101010.bmp",
        size=(64, 64),
        color=(200, 20, 20),
    )
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        instance.show_library()
        # الشريط العلوي فيه سهم تحديث واحد فقط: القراءة الكاملة ليست هناك
        header_stack: list[object] = [instance.root]
        header: list[object] = []
        while header_stack:
            current = header_stack.pop()
            header.append(current)
            content = getattr(current, "content", None)
            if content is not None and not isinstance(content, str):
                header_stack.append(content)
            header_stack.extend(getattr(current, "controls", None) or [])
        assert not [
            item
            for item in header
            if isinstance(item, ft.TextButton)
            and (item.content or "") == "إعادة القراءة"
        ], "القراءة الكاملة يجب أن تكون في الإعدادات لا في الشريط"

        instance.open_library_dialog()
        stack: list[object] = [page.dialogs[-1]]
        controls: list[object] = []
        while stack:
            current = stack.pop()
            controls.append(current)
            content = getattr(current, "content", None)
            if content is not None and not isinstance(content, str):
                stack.append(content)
            stack.extend(getattr(current, "controls", None) or [])

        button = next(
            item
            for item in controls
            if isinstance(item, ft.TextButton) and (item.content or "") == "إعادة القراءة"
        )
        assert button.tooltip == "إعادة القراءة من القرص"
        assert any(
            isinstance(item, ft.Text)
            and "تتجاهل حجمها وتاريخها" in (item.value or "")
            for item in controls
        ), "لا شرح بجانب الزر يقول لماذا هي أبطأ"

        before = entry.content_hash
        before_size = path.stat().st_size
        before_mtime = path.stat().st_mtime
        Image.new("RGB", (64, 64), (20, 20, 200)).save(path)
        assert path.stat().st_size == before_size
        os.utime(path, (before_mtime, before_mtime))
        assert library.scan() == 0

        button.on_click(None)

        assert library.all_entries()[0].content_hash != before
        snack = page.dialogs[-1]
        assert isinstance(snack, ft.SnackBar)
        assert "تغيّر محتوى صورة واحدة" in snack.content.value
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_preview_name_changes_with_the_image(tmp_path: Path) -> None:
    import os
    import time

    make_image(tmp_path / "Data" / "d" / "2026-08-02_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        first = library.preview_path(entry)
        second = library.preview_path(entry)
        assert first == second  # نفس الملف ما دام الأصل لم يتغيّر

        time.sleep(0.01)
        make_image(entry.path, size=(500, 700), color=(10, 90, 10))
        os.utime(entry.path, None)
        third = library.preview_path(entry)
        assert third != first
        assert third.exists() and not first.exists()
    finally:
        library.close()


def test_a_crop_ratio_keeps_the_selection_in_that_shape(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-09-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        instance.show_crop(entry, return_to_detail=False)

        source_w, source_h = instance._crop_source

        def box_aspect() -> float:
            left, top, right, bottom = instance._box
            return ((right - left) * source_w) / ((bottom - top) * source_h)

        instance._set_aspect(1.0, "1:1")
        assert abs(box_aspect() - 1.0) < 0.01
        assert "1:1" in instance.selection_label.value

        # السحب بعد اختيار النسبة يبقى عليها
        instance._set_aspect(16 / 9, "16:9")
        drag(instance, (2, 2), (210, 40))
        assert abs(box_aspect() - 16 / 9) < 0.02

        # نسبة حرة: السحب خارج الإطار يرسم إطاراً جديداً بمقاس ما سُحب
        instance._set_aspect(None, "حر")
        drag(instance, (300, 300), (500, 330))
        left, top, right, bottom = instance._box
        display_w, display_h = instance._fit_size
        assert abs((right - left) - 200 / display_w) < 0.001
        assert abs((bottom - top) - 30 / display_h) < 0.001
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_photo_added_without_a_thumbnail_says_so_and_records_it(
    tmp_path: Path, monkeypatch
) -> None:
    """الفشل كان يُبتلع: الصورة تُضاف، ولا مصغرة، ولا تحذير يعرف بالسبب."""
    source = make_image(tmp_path / "outside" / "new.jpg", size=(700, 500))
    library = Library(root=tmp_path, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:

        def full_disk(entry):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(library, "ensure_thumbnail", full_disk)
        instance.show_add_form(
            source, __import__("datetime").datetime(2026, 9, 2, 10, 10, 10), "name"
        )
        controls = instance.root.content.content.controls
        column = controls[1].content.controls[1]
        save_button = [
            control
            for row in column.controls
            if isinstance(row, ft.Row)
            for control in row.controls
            if isinstance(control, ft.FilledButton)
        ][0]
        save_button.on_click(None)

        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        said = [text for text in texts if "تعذّرت مصغرتها" in text]
        assert said, texts
        assert "القرص ممتلئ" in said[-1]
        assert "أعد المحاولة من شاشة التفاصيل" in said[-1]
        # مسجّل، فيظهر تحذير المكتبة لاحقاً بدل أن تبقى البطاقة بلا سبب
        assert len(library.thumb_failure_map()) == 1
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_add_form_can_go_straight_to_the_crop(tmp_path: Path) -> None:
    source = make_image(tmp_path / "outside" / "new.jpg", size=(700, 500))
    library = Library(root=tmp_path, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_add_form(
            source,
            __import__("datetime").datetime(2026, 9, 2, 10, 10, 10),
            "name",
        )
        controls = instance.root.content.content.controls
        column = controls[1].content.controls[1]
        checkbox = [c for c in column.controls if isinstance(c, ft.Checkbox)][0]
        assert checkbox.label == "قص المصغرة الآن"
        assert checkbox.value is False  # اختياري، لا خطوة إلزامية

        checkbox.value = True
        save_button = [
            c
            for c in column.controls
            if isinstance(c, ft.Row)
            for c in c.controls
            if isinstance(c, ft.FilledButton)
        ][0]
        save_button.on_click(None)

        assert instance.current is not None
        assert instance.selection_label is not None
        assert instance._crop_source[0] == 700
    finally:
        instance.thumbs.stop()
        library.close()


def test_rotating_from_the_crop_screen_turns_the_image(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-10-01_101010.jpg", size=(800, 600))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        instance.show_crop(entry, return_to_detail=False)
        assert instance._crop_source == (800, 600)

        instance._rotate(entry, 1)

        assert entry.rotate == 1
        assert instance._crop_source == (600, 800)
        assert entry.crop is None  # القص القديم لا يُطبَّق على اتجاه جديد
        assert entry.thumb_path is not None and entry.thumb_path.exists()
        assert entry.card_path is not None and entry.card_path.exists()
        with Image.open(library.preview_path(entry)) as preview:
            assert preview.height > preview.width

        instance._rotate(entry, 1)
        assert entry.rotate == 2
        assert instance._crop_source == (800, 600)
    finally:
        instance.thumbs.stop()
        library.close()


def test_straightening_keeps_the_original_and_clears_the_crop(tmp_path: Path) -> None:
    path = make_image(tmp_path / "Data" / "d" / "2026-11-01_101010.jpg", size=(800, 600))
    before = path.read_bytes()
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        library.make_thumbnail(entry, (0.1, 0.1, 0.9, 0.9))
        assert entry.crop is not None
        first_preview = library.preview_path(entry)

        instance.show_crop(entry, return_to_detail=False)
        instance._straighten(entry, 4.5)

        assert entry.angle == 4.5
        assert entry.crop is None
        # التسوية تقصّ ما حول أكبر مستطيل داخلها، فالأبعاد تقل قليلاً والنسبة تبقى
        width, height = instance._crop_source
        assert width < 800 and height < 600
        assert abs(width / height - 800 / 600) < 0.02
        assert entry.thumb_path is not None and entry.thumb_path.exists()
        assert entry.card_path is not None and entry.card_path.exists()
        second_preview = library.preview_path(entry)
        assert second_preview != first_preview
        assert second_preview.exists() and not first_preview.exists()
        # الأصل لا يُكتب أبداً: الصورة في Data كما جاءت
        assert path.read_bytes() == before
    finally:
        instance.thumbs.stop()
        library.close()


def _mark_missing_in_index(library, rel_path: str) -> None:
    """يجعل الفهرس يقول إن هذه الصورة لم تعد على القرص.

    الحالة تُكتب في الفهرس مباشرة لأن التحذير يقرأ الفهرس، ولا يُلمس أي ملف:
    نقل ملف مفتوح كان يفشل على ويندوز (WinError 32) مرة ويمرّ مرة أخرى بحسب
    ما إذا كان العامل يقرأ الصورة في تلك اللحظة. هذا لا يسبق أحداً.
    """
    library.conn.execute(
        "UPDATE items SET status = 'missing' WHERE rel_path = ?", (rel_path,)
    )
    library.conn.commit()


def _all_controls(control) -> list:
    found: list = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def _all_texts(control) -> list[str]:
    return [
        node.value
        for node in _all_controls(control)
        if isinstance(node, ft.Text) and isinstance(node.value, str)
    ]


def _image_sources(control) -> list[str]:
    """يجمع مصادر كل عناصر الصور داخل شجرة التحكم."""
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


def test_detail_shows_the_adjusted_image_and_exports_it(tmp_path: Path) -> None:
    path = make_image(tmp_path / "Data" / "d" / "2026-11-04_090000.jpg", size=(800, 600))
    before = path.read_bytes()
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        library.rotate_entry(entry, 1)
        library.set_angle(entry, 3.0)
        instance.show_detail(entry)

        # الشاشة تعرض المعاينة المصحّحة لا الملف الأصلي
        shown = _image_sources(instance.root.content)
        assert str(library.preview_path(entry)) in shown
        assert str(entry.path) not in shown

        instance._export(entry, None)
        exported = tmp_path / "Edited" / "2026-11-04_090000-edited.jpg"
        assert exported.exists()
        assert path.read_bytes() == before
    finally:
        instance.thumbs.stop()
        library.close()


def _three_images(tmp_path: Path) -> Library:
    for index in range(3):
        make_image(
            tmp_path / "Data" / "d" / f"2026-11-0{index + 1}_090000.jpg", size=(400, 300)
        )
    return Library(root=tmp_path)


def test_batch_rotate_turns_only_the_selected_images(tmp_path: Path) -> None:
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        assert instance.select_mode is True
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[1])
        assert len(instance.selected) == 2
        # الشارة تعرض صح للمختار وإضافة لغير المختار
        assert instance._badges[entries[0].rel_path].content.icon == ft.Icons.CHECK
        assert instance._badges[entries[2].rel_path].content.icon == ft.Icons.ADD

        instance._batch_rotate(None)

        assert entries[0].rotate == 1
        assert entries[1].rotate == 1
        assert entries[2].rotate == 0
        assert instance.select_mode is False
        assert instance.selected == {}
    finally:
        instance.thumbs.stop()
        library.close()


def test_batch_export_writes_every_selected_image(tmp_path: Path) -> None:
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[2])

        instance._batch_export(None)

        written = sorted(p.name for p in (tmp_path / "Edited").glob("*.jpg"))
        assert written == ["2026-11-01_090000-edited.jpg", "2026-11-03_090000-edited.jpg"]
        assert len(library.all_entries()) == 3  # المكتبة لم تتضاعف
    finally:
        instance.thumbs.stop()
        library.close()


def test_batch_delete_states_the_count_then_trashes_them(tmp_path: Path) -> None:
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[1])

        instance._batch_delete(None)
        dialog = page.dialogs[-1]
        assert isinstance(dialog, ft.AlertDialog)
        # العدد مذكور بالكلمات: "صورتين" لا رقم بجانب مفرد
        assert "صورتين" in dialog.content.value
        dialog.actions[1].on_click(None)

        assert library.count() == 1
        assert len(library.trashed_entries()) == 2
        # الأرقام على الشاشة لا في قاعدة البيانات وحدها: «السلة 0» بعد نقل
        # صورتين رقم خاطئ يقرأه المستخدم ويصدّقه.
        sidebar = instance._sidebar_cache[2]
        assert sidebar["all"].value == "1"
        assert sidebar["trash"].value == "2"
    finally:
        instance.thumbs.stop()
        library.close()


def test_undo_after_a_batch_delete_puts_the_sidebar_numbers_back(tmp_path: Path) -> None:
    """التراجع يعيد الصور، والأرقام معها: زر التراجع يُضغط ليرى العدد يعود."""
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[1])
        instance._batch_delete(None)
        page.dialogs[-1].actions[1].on_click(None)
        sidebar = instance._sidebar_cache[2]
        assert (sidebar["all"].value, sidebar["trash"].value) == ("1", "2")

        toast = page.dialogs[-1]
        assert isinstance(toast, ft.SnackBar)
        assert toast.action == "تراجع"
        toast.on_action(None)

        assert library.count() == 3
        assert library.count("trashed") == 0
        sidebar = instance._sidebar_cache[2]
        assert (sidebar["all"].value, sidebar["trash"].value) == ("3", "0")
    finally:
        instance.thumbs.stop()
        library.close()


def test_an_undo_that_cannot_restore_says_which_and_why(
    tmp_path: Path, monkeypatch
) -> None:
    """تراجع يعيد صورتين ويفشل في الثالثة: لا يمرّ صامتاً."""
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[1])
        instance._batch_delete(None)
        page.dialogs[-1].actions[1].on_click(None)
        toast = page.dialogs[-1]
        assert isinstance(toast, ft.SnackBar)

        real_restore = library.restore_from_trash
        calls = {"count": 0}

        def flaky(entry):
            calls["count"] += 1
            if calls["count"] == 1:
                raise OSError(errno.EACCES, "Permission denied")
            return real_restore(entry)

        monkeypatch.setattr(library, "restore_from_trash", flaky)
        toast.on_action(None)

        assert library.count("trashed") == 1
        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        said = [text for text in texts if "تعذّرت" in text]
        assert said, texts
        assert entries[0].name in said[-1] or entries[1].name in said[-1]
        assert "لا صلاحية" in said[-1]
        assert "أعد المحاولة من السلة" in said[-1]
        sidebar = instance._sidebar_cache[2]
        assert sidebar["trash"].value == "1"
    finally:
        instance.thumbs.stop()
        library.close()


def test_batch_crop_walks_through_the_selection(tmp_path: Path) -> None:
    library = _three_images(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance._on_toggle_select_mode(None)
        entries = library.all_entries()
        instance._on_card_click(entries[0])
        instance._on_card_click(entries[1])

        instance._batch_crop(None)

        assert instance.current is not None
        assert instance.current.rel_path == entries[0].rel_path
        assert [entry.rel_path for entry in instance.crop_queue] == [entries[1].rel_path]
        assert instance._save_crop(entries[0]) is True

        instance._advance_crop_queue()
        assert instance.current is not None
        assert instance.current.rel_path == entries[1].rel_path
        assert instance._save_crop(entries[1]) is True

        instance._advance_crop_queue()
        assert instance.crop_queue == []
        assert instance.current is None  # عاد إلى المكتبة
    finally:
        instance.thumbs.stop()
        library.close()


def _texts_in(control) -> list[str]:
    """كل النصوص داخل عنصر تحكم، لفحص ما يظهر على الشاشة."""
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        text = getattr(node, "text", None)
        if isinstance(text, str):
            found.append(text)
        # زر Flet يحمل نصه في content، إما نصاً أو عنصر Text
        content = getattr(node, "content", None)
        if isinstance(content, str):
            found.append(content)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


@pytest.mark.parametrize(("width", "height"), [(1488, 787), (1280, 700), (1024, 560)])
def test_the_crop_actions_stay_inside_the_window(
    tmp_path: Path, width: int, height: int
) -> None:
    """شريط التسوية دفع زر الحفظ خارج الشاشة عند المستخدم؛ هذا يفحص الهندسة."""
    make_image(tmp_path / "Data" / "d" / "2026-12-07_090000.jpg", size=(1600, 1200))
    library = Library(root=tmp_path)
    page = FakePage()
    page.width, page.height = width, height
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        instance.show_crop(entry, return_to_detail=False)

        body = instance.root.content.content
        assert isinstance(body, ft.Column)
        content = body.controls[0]
        footer = body.controls[-1]
        # الأزرار مثبّتة خارج منطقة التمرير: صف جديد لا يدفعها خارج الشاشة
        assert isinstance(content, ft.Column)
        assert content.scroll is not None
        assert all(control is not footer for control in content.controls)
        labels = _texts_in(footer)
        assert "حفظ المصغرة" in labels
        assert "تخطي" in labels

        # والمعاينة مع الصفوف المحجوزة تبقى داخل ارتفاع النافذة
        preview_height = instance._crop_dims[1]
        assert preview_height >= instance.CROP_MIN_PREVIEW
        assert preview_height + instance.CROP_RESERVED_HEIGHT <= height
    finally:
        instance.thumbs.stop()
        library.close()


def _expanding_children_in_wrapping_rows(control) -> list[str]:
    """أبناء متمددون داخل صفوف تلتف، وهي التي تمدّ الصف إلى الفراغ المتبقي."""
    offenders: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Row) and node.wrap:
            offenders.extend(
                type(child).__name__
                for child in node.controls
                if getattr(child, "expand", None)
            )
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return offenders


def test_no_screen_stretches_a_wrapping_row(tmp_path: Path) -> None:
    """عنصر متمدد داخل صف يلتف يغطي الشاشة بكتلة رمادية، كما حدث في القص والتحديد."""
    make_image(tmp_path / "Data" / "d" / "2026-12-09_090000.jpg", size=(1600, 1200))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]

        instance.show_library()
        assert _expanding_children_in_wrapping_rows(instance.root.content) == []

        instance._on_toggle_select_mode(None)
        instance._on_card_click(entry)
        assert _expanding_children_in_wrapping_rows(instance.root.content) == []

        instance.show_detail(entry)
        assert _expanding_children_in_wrapping_rows(instance.root.content) == []

        instance.show_crop(entry, return_to_detail=False)
        assert _expanding_children_in_wrapping_rows(instance.root.content) == []

        instance.show_add_form(entry.path, entry.date, entry.date_source or "name")
        assert _expanding_children_in_wrapping_rows(instance.root.content) == []
    finally:
        instance.thumbs.stop()
        library.close()


# ---------------------------------------------------------------------------
# مجلد المكتبة: إنشاؤه، واختيار مجلد آخر، وحفظ الاختيار
# ---------------------------------------------------------------------------


def test_a_missing_data_folder_opens_the_create_dialog(tmp_path: Path) -> None:
    """لا يترك البرنامج المستخدم أمام تحذير بلا زر: حوار فيه الطريقان."""
    root = tmp_path / "empty"
    root.mkdir()
    library = Library(root=root)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert not (root / "Data").is_dir()
        dialog = page.dialogs[-1]
        assert isinstance(dialog, ft.AlertDialog)
        assert dialog.modal is True
        labels = [action.content for action in dialog.actions if isinstance(action.content, str)]
        assert "إنشاء المجلد" in labels
        assert "اختيار مجلد آخر" in labels
        # الحوار يقول أي مجلد بالضبط، لا "مجلد Data" مجهولاً
        body = " ".join(
            control.value
            for control in dialog.content.controls
            if isinstance(control, ft.Text)
        )
        assert str(root / "Data") in body
        # والتحذير الأحمر نفسه يحمل زراً لا نصاً فقط
        alert = instance._build_alerts()[0]
        action = alert.content.controls[-1]
        assert isinstance(action, ft.TextButton)
    finally:
        instance.thumbs.stop()
        instance.library.close()


def test_creating_the_missing_folder_clears_the_red_notice(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    library = Library(root=root)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert len(instance._build_alerts()) == 1
        instance._create_library_folder(None)
        assert (root / "Data").is_dir()
        assert instance.library.data_available is True
        assert instance._build_alerts() == []
    finally:
        instance.thumbs.stop()
        instance.library.close()


def test_choosing_another_folder_opens_its_index_and_saves_it(
    tmp_path: Path, monkeypatch
) -> None:
    """مكتبة قائمة تُفتح بفهرسها لا فارغة، والاختيار يُحفظ خارج المكتبة."""
    settings = tmp_path / "cfg" / "settings.json"
    monkeypatch.setattr(core, "settings_file", lambda: settings)
    make_image(tmp_path / "other" / "Data" / "d" / "2026-06-01_120000.jpg")
    Library(root=tmp_path / "other").close()  # يبني الفهرس أولاً

    root = tmp_path / "empty"
    root.mkdir()
    library = Library(root=root)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance._reload_library(tmp_path / "other")
        assert instance.library.root == tmp_path / "other"
        assert instance.library.data_available is True
        assert instance.library.count() == 1
        # الملف JSON: على ويندوز تُكتب كل شرطة مائلة مهرَّبة، فالبحث عن
        # المسار كنص خام يفشل هناك وينجح على لينكس. نقرأ القيمة بعد التحليل.
        saved = json.loads(settings.read_text(encoding="utf-8"))
        assert saved["library_root"] == str(tmp_path / "other")
        # ما اختاره في المكتبة القديمة لا يُنقل إلى الجديدة
        assert instance.selected == {}
        assert instance.active_category is None
    finally:
        instance.thumbs.stop()
        instance.library.close()


def test_an_unreachable_library_folder_does_not_stop_the_app(
    tmp_path: Path, monkeypatch
) -> None:
    """قرص خارجي منفصل: يُفتح البرنامج مع تحذير يسمّي المسار، لا يسقط."""
    gone = tmp_path / "gone" / "lib"
    # البديل يقبل وسيط ``problems`` الذي صار للدالة الحقيقية.
    monkeypatch.setattr(
        app_module, "load_library_root", lambda default, **_kwargs: gone
    )
    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path / "app")
    (tmp_path / "app").mkdir()
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, auto_scan=False)
    try:
        assert instance.library.root == tmp_path / "app"
        assert str(gone) in str(instance._startup_error)
        assert page.dialogs  # الحوار ما زال معروضاً ليختار المستخدم مجلداً
    finally:
        instance.thumbs.stop()
        instance.library.close()


def test_a_folder_that_cannot_be_opened_keeps_the_current_library(
    tmp_path: Path, monkeypatch
) -> None:
    """مجلد بلا صلاحية كتابة: رسالة تشرح السبب، والمكتبة الحالية كما هي."""
    root = tmp_path / "empty"
    root.mkdir()
    library = Library(root=root)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    def boom(*args, **kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(settings_module, "Library", boom)
    try:
        instance._reload_library(tmp_path / "readonly")
        assert instance.library is library
        assert isinstance(page.dialogs[-1], ft.AlertDialog)
        assert isinstance(page.dialogs[-2], ft.SnackBar)
    finally:
        instance.thumbs.stop()
        instance.library.close()


def test_the_folder_dialog_offers_to_clear_the_preview_cache(app) -> None:
    """سؤال "لماذا مجلد المكتبة كبير" يُجاب في المكان الذي يُقرأ فيه الحجم."""
    instance, page, library = app
    entry = library.all_entries()[0]
    library.preview_path(entry)

    instance.open_library_dialog()
    dialog = page.dialogs[-1]
    rows = [control for control in dialog.content.controls if isinstance(control, ft.Row)]
    assert rows, "لا صف للمعاينات في حوار مجلد المكتبة"
    buttons = [item for item in rows[0].controls if isinstance(item, ft.TextButton)]
    assert buttons and buttons[0].content == "تنظيف"

    instance._clear_previews(None)
    assert library.preview_stats() == (0, 0)


def test_a_card_keeps_room_for_both_caption_lines(app) -> None:
    """البطاقة: المصغرة تتمدد والشرح بارتفاعه الكامل، فلا يُقص السطر الثاني.

    خلية الشبكة ثابتة الارتفاع، فلو كان للمصغرة ارتفاع ثابت لدفع الشرح خارج
    البطاقة عند أي مقاس نافذة أصغر. القاعدة: الشرح هو الذي يحتفظ بارتفاعه،
    والمصغرة هي التي تتنازل.
    """
    instance, page, library = app
    entry = library.all_entries()[0]
    card = instance._card(entry)
    # البطاقة صارت زراً يحمل التركيز، ومحتواه هو البطاقة نفسها.
    assert isinstance(card, ft.TextButton), "البطاقة ليست زراً، فلا تصل إليها لوحة المفاتيح"
    column = card.content.content
    assert isinstance(column, ft.Column)
    media, caption = column.controls[0], column.controls[1]

    # الشارة والوسوم تُغلِّف المصغرة في Stack، والمهم أن يتمدد الغلاف أيضاً
    assert media.expand is True, "المصغرة يجب أن تتمدد، لا أن تحمل ارتفاعاً ثابتاً"
    if isinstance(media, ft.Stack):
        assert media.controls[0].expand is True
    assert caption.height == library_module.CARD_CAPTION_HEIGHT
    lines = caption.content.controls
    assert len(lines) == 2
    padding = caption.padding
    # ارتفاع سطر سخي (1.3 من حجم الخط) حتى لا يمرّ التقدير على الحد
    needed = (
        padding.top
        + padding.bottom
        + lines[0].size * 1.3
        + caption.content.spacing
        + lines[1].size * 1.3
    )
    assert caption.height >= needed, f"الشرح يحتاج {needed:.0f} والمحجوز {caption.height}"


def test_the_header_offers_a_folder_import(app) -> None:
    instance, page, library = app
    header = instance._build_header()
    labels = [
        control.content
        for control in header.content.controls
        if isinstance(control, ft.OutlinedButton)
    ]
    assert "إضافة مجلد" in labels


def walk_controls(control) -> list[object]:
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


def test_the_count_line_gets_its_own_line_at_the_minimum_width(app) -> None:
    """عند 920 كان العدّ يُرسم فوق الشريط الجانبي، ثم صار يُقصّ إلى «8 …».

    قيس بالبكسل: آخر رقم من العدّ وقع عند 682 وحدّ لوحة الشريط 628، فمرّ النصّ
    فوق الأبيض. وإسكاته بجعله هو المتمدد أعطاه 45 بكسل فقط فصار «8 …»: عدّ لا
    يُقرأ. فالسطر الواحد عند الضيق ليس حلاً بأي من الشكلين.
    """
    instance, page, library = app
    page.width, page.height = 920, 640
    instance.show_library()
    count = instance.count_text
    assert count.max_lines == 1, "سطران يدفعان صفّ الفلاتر إلى ارتفاعين"
    assert count.overflow == ft.TextOverflow.ELLIPSIS, "بلا علامة القصّ لا يُعرف أنه مقصوص"
    narrow = instance.filter_host.content
    assert isinstance(narrow, ft.Column), "عند 920 العدّ والمفاتيح سطران"
    first_row = narrow.controls[0]
    assert isinstance(first_row, ft.Row) and len(first_row.controls) == 1, (
        "العدّ في سطره وحده: صفّ يشاركه المفاتيح يعيد القصّ"
    )
    assert getattr(first_row.controls[0], "content", None) is count

    page.width = 1200
    instance.show_library()
    wide = instance.filter_host.content
    assert isinstance(wide, ft.Row), "العرض الواسع يحمل العدّ والمفاتيح في سطر"
    # بالقيمة لا بالهوية: Flet ينسخ عنصر التحكّم عند ربطه بثانٍ، والهوية
    # تختلف بين بناءين. المهم أن العدّ هو أول ما في السطر، لا من نسخه.
    assert any(
        getattr(getattr(child, "content", None), "value", None) == count.value
        for child in wide.controls
    )


def test_the_header_title_cannot_draw_outside_its_box_at_the_minimum_width(app) -> None:
    """الحد الأدنى المعلن 920x640: كان العنوان يُرسم خارج الترويسة ويُقطع.

    قيس في نافذة حقيقية 920x640: "مكتبة الصور" ظهر "مور" عند حافة النافذة،
    والعنوان الفرعي فقد نصفه. اسم البرنامج المقطوع يُقرأ كعطل في الشاشة،
    فالعنوان محبوس في صندوقه يُقصّ بعلامة بدل أن يخرج عنه.
    """
    instance, page, library = app
    page.width, page.height = 920, 640
    header = instance._build_header()
    texts = [c for c in walk_controls(header) if isinstance(c, ft.Text)]
    title = [t for t in texts if t.value == "مكتبة الصور"]
    assert title, "العنوان يجب أن يبقى في الترويسة"
    assert title[0].max_lines == 1, "سطر واحد: سطران يدفعان الترويسة إلى الارتفاع"
    assert title[0].overflow == ft.TextOverflow.ELLIPSIS, "بلا علامة القصّ لا يُعرف أنه مقصوص"
    subtitle = [t for t in texts if t.value.startswith("نظّم صورك")]
    assert subtitle, "العنوان الفرعي يجب أن يبقى"
    assert subtitle[0].max_lines == 1
    assert subtitle[0].overflow == ft.TextOverflow.ELLIPSIS


def test_the_narrow_header_keeps_the_secondary_actions_as_icons(app) -> None:
    """عند 920 لا تتسع أسماء الأزرار الخمسة مع العنوان: الأيقونة تحملها.

    الاسم لا يُحذف، ينتقل إلى التلميح، فيبقى الإجراء معروفاً بلا أن يزاحم
    العنوان على العرض.
    """
    instance, page, library = app
    page.width = 920
    narrow = instance._build_header()
    labels = [c.content for c in walk_controls(narrow) if isinstance(c, ft.TextButton)]
    for label in ("مقارنة الألوان", "التقاط", "تحديد"):
        assert label not in labels, f"«{label}» يزاحم العنوان عند 920"
    tips = [c.tooltip for c in walk_controls(narrow) if isinstance(c, ft.IconButton)]
    for label in ("مقارنة الألوان", "التقاط", "تحديد"):
        assert any(tip and tip.startswith(label) for tip in tips), (
            f"«{label}» اختفى بلا تلميح: إجراء مفقود لا إجراء مضغوط"
        )

    page.width = 1200
    wide = instance._build_header()
    wide_labels = [c.content for c in walk_controls(wide) if isinstance(c, ft.TextButton)]
    assert "مقارنة الألوان" in wide_labels, "العرض الواسع يحمل الاسم كاملاً"


def test_resizing_to_the_minimum_rebuilds_the_header(app) -> None:
    """تغيير الحجم لا يعيد بناء الترويسة وحده: الشبكة تحفظ موضعها.

    بلا هذا تبقى الترويسة مبنيّة لعرض النافذة السابق، فيعود القصّ عند 920
    رغم أن البناء عند 920 سليم.
    """
    instance, page, library = app
    page.width, page.height = 1280, 720
    instance.show_library()
    assert instance._header_narrow_state is False
    page.width, page.height = 920, 640
    instance._on_page_resize()
    assert instance._header_narrow_state is True
    labels = [
        c.content
        for c in walk_controls(instance.header_host)
        if isinstance(c, ft.TextButton)
    ]
    assert "مقارنة الألوان" not in labels, "الترويسة لم تُعد بناء بعد التصغير"


def test_importing_a_folder_says_what_it_added_and_what_it_skipped(
    tmp_path: Path,
) -> None:
    """الاستيراد في الخلفية ينتهي برسالة تقول المُضاف والمُتخطّى، لا صمت."""
    (tmp_path / "lib").mkdir()
    library = Library(root=tmp_path / "lib")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    source = tmp_path / "خارج" / "مجلد"
    make_image(source / "أ.jpg", color=(200, 10, 10))
    make_image(source / "ب.jpg", color=(10, 200, 10))

    instance._start_import(source)
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar)
    assert "أُضيفت صورتان" in snack.content.value

    # التشغيل الثاني: لا يضيف شيئاً ويقول كم تُخطّي
    instance._start_import(source)
    snack = page.dialogs[-1]
    assert "لم تُضف صور" in snack.content.value
    assert "تُخطّيت صورتان موجودتان بالفعل" in snack.content.value
    instance.thumbs.stop()
    library.close()


def test_importing_a_folder_inside_the_library_is_refused_with_a_reason(app) -> None:
    instance, page, library = app
    instance._start_import(library.data_dir)
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar)
    assert "داخل مكتبتك" in snack.content.value


def test_the_import_dialog_counts_the_tree_while_it_walks(app) -> None:
    """مرحلة الفحص تعرض رقماً يزيد، لا شريطاً ساكناً بلا معنى."""
    instance, page, library = app
    instance._import_bar = ft.ProgressBar(value=0)
    instance._import_status = ft.Text("جارٍ فحص المجلد …")
    instance._import_counting(37)
    assert "37" in instance._import_status.value
    assert instance._import_bar.value is None  # شريط غير محدد أثناء المشي


def test_the_search_index_is_built_once_and_says_how_many_photos(tmp_path: Path) -> None:
    """بناء الفهرس يقع مرة واحدة، ويقول بكم صورة، ولا يتكرر في الإقلاع التالي."""
    make_image(tmp_path / "lib" / "Data" / "d" / "2026-05-01_101010.jpg")
    make_image(
        tmp_path / "lib" / "Data" / "d" / "2026-05-02_101010.jpg", color=(90, 30, 30)
    )
    library = Library(root=tmp_path / "lib")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    assert library.needs_search_index

    instance._background_scan()
    texts = [
        item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
    ]
    assert any("جارٍ بناء فهرس البحث" in text for text in texts)
    assert texts[-1] == "فهرس البحث جاهز: " + photo_count(2)

    # الإقلاع التالي: لا بناء ولا رسالة.
    before = len(page.dialogs)
    instance._background_scan()
    assert len(page.dialogs) == before
    instance.thumbs.stop()
    library.close()


def _find(control, kind):
    """أول عنصر من النوع المطلوب داخل شجرة عناصر الحوار."""
    if isinstance(control, kind):
        return control
    for child in getattr(control, "controls", None) or []:
        found = _find(child, kind)
        if found is not None:
            return found
    content = getattr(control, "content", None)
    return _find(content, kind) if content is not None else None


def _confirm(dialog) -> None:
    """يضغط الزر الأساسي في الحوار، كما يفعل المستخدم."""
    button = [item for item in dialog.actions if isinstance(item, ft.FilledButton)][0]
    button.on_click(None)


def test_a_move_names_the_category_the_photo_went_to(app) -> None:
    """بعد النقل: الاسم، لا "التصنيف الجديد"؛ القائمة قد تنزلق إلى غيره."""
    instance, page, library = app
    entry = library.all_entries()[0]
    category = library.create_category("طبيعة")
    instance._move_dialog(entry)
    dropdown = _find(page.dialogs[-1].content, ft.Dropdown)
    dropdown.value = category
    _confirm(page.dialogs[-1])

    assert library.folder_of(entry.rel_path) == category
    assert page.dialogs[-1].content.value == f"نُقلت الصورة إلى «{category}»"


def test_a_rename_says_the_new_name(app) -> None:
    instance, page, library = app
    entry = library.all_entries()[0]
    instance._rename_dialog(entry)
    field = _find(page.dialogs[-1].content, ft.TextField)
    field.value = "بحر-2026.jpg"
    _confirm(page.dialogs[-1])

    assert entry.name == "بحر-2026.jpg"
    assert page.dialogs[-1].content.value == "سُمّيت الصورة «بحر-2026.jpg»"


def test_linking_says_how_many_photos_were_linked(app) -> None:
    instance, page, library = app
    entries = library.all_entries()
    instance._open_link_dialog(entries[0])
    box = _find(page.dialogs[-1].content, ft.Checkbox)
    box.value = True
    box.on_change(type("E", (), {"control": box})())
    _confirm(page.dialogs[-1])

    assert library.duplicate_group_of(entries[0].rel_path)
    assert page.dialogs[-1].content.value == f"تم ربط {photo_count(2, accusative=True)} كتكرارات"


def test_a_permanent_delete_names_the_photo(app) -> None:
    instance, page, library = app
    entry = library.all_entries()[0]
    instance._delete_dialog(entry)
    purge = _find(page.dialogs[-1].content, ft.Checkbox)
    purge.value = True
    _confirm(page.dialogs[-1])

    assert not entry.path.exists()
    assert page.dialogs[-1].content.value == f"حُذفت «{entry.name}» نهائياً"


def test_a_refresh_with_nothing_new_says_so(app) -> None:
    instance, page, library = app
    instance._on_refresh(None)
    said = page.dialogs[-1].content.value
    # السطر صار يقول ما فُعل فعلاً: قرأ كم، وأضاف كم (صفر هنا)، وتغيّر كم.
    assert "قُرئت" in said, said
    assert "ولم يُضَف شيء" in said, said


def test_the_rescan_offers_a_stop_and_says_where_it_stopped(app) -> None:
    """القراءة الكاملة تفتح حواراً بزر إيقاف، والإيقاف يقول كم قرأ."""
    instance, page, library = app
    stop = threading.Event()
    stop.set()
    status = ft.Text("جارٍ إعادة قراءة كل الصور من القرص…")
    instance._stop_rescan(stop, status)
    assert stop.is_set()
    assert "الإيقاف" in status.value

    instance._rescan_now(stop, status)
    message = page.dialogs[-1].content.value
    assert message.startswith("أُوقفت إعادة القراءة بعد")


def test_a_rescan_that_finishes_says_what_changed(app) -> None:
    instance, page, library = app
    instance._rescan_now()
    message = page.dialogs[-1].content.value
    assert message.startswith("أُعيدت القراءة")


def _select_all(instance, library) -> list:
    entries = library.all_entries()
    for entry in entries:
        instance.selected[entry.rel_path] = entry
    instance.select_mode = True
    return entries


def test_batch_export_says_what_it_wrote_and_to_where(app) -> None:
    """التصدير الجماعي: حوار تقدّم يُفتح ويُغلق، والرسالة تقول العدد والوجهة."""
    instance, page, library = app
    entries = _select_all(instance, library)
    instance._batch_export(None)

    assert page.dialogs[-1].content.value == (
        f"صُدّرت {photo_count(len(entries))} إلى مجلد Edited"
    )
    assert len(list(library.edited_dir.rglob("*.jpg"))) == len(entries)


def test_batch_delete_confirms_and_undo_brings_them_back(app) -> None:
    instance, page, library = app
    entries = _select_all(instance, library)
    instance._batch_delete(None)
    _confirm(page.dialogs[-1])

    assert library.count("trashed") == len(entries)
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar)
    assert snack.action == "تراجع"
    snack.on_action(None)
    assert library.count("ok") == len(entries)

def test_the_empty_state_names_the_duplicate_filter_instead_of_the_search(
    tmp_path: Path,
) -> None:
    """«إخفاء المكرر» يخفي كل ما بقي: الرسالة القديمة كانت تتهم خانة بحث فارغة.

    الصور في تصنيفين: الأحدث في «b» والأقدم في «a». فتح «a» يُظهر صورةً
    واحدة، وهي المخفيّة كمكرر، فتكون الشاشة فارغة بسبب فلتر المكرر لا بسبب
    البحث. (الصياغة الأولى كانت تُلغي الأحدث إلى السلة وتعتمد على بقائه في
    المجموعة ليُخفي الآخر - وهو العيب نفسه: صورة في السلة تُخفي صورة في
    المكتبة.)
    """
    make_image(tmp_path / "Data" / "b" / "2026-11-02_090000.jpg", size=(400, 300))
    make_image(tmp_path / "Data" / "a" / "2026-11-01_090000.jpg", size=(400, 300))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        rels = [entry.rel_path for entry in library.all_entries()]
        library.link_duplicates(rels)
        hidden = library.dedupe_excluded()
        assert hidden == ["a/2026-11-01_090000.jpg"], hidden
        instance.active_category = "a"
        instance.hide_duplicates = True
        instance._refresh_list()

        assert instance._loaded == 0, "الفلتر لم يخفِ كل ما بقي"
        said = " ".join(_all_texts(instance.list_area.controls[0]))
        assert "مسجّل كمكرر" in said
        assert "أطفئه لتراها" in said
        assert "امسح خانة البحث" not in said
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_empty_search_offers_one_click_to_clear_it(tmp_path: Path) -> None:
    """المخرج كان مكتوباً كنص: يُنفَّذ بزر واحد بدل تحديد النص وحذفه."""
    make_image(tmp_path / "Data" / "d" / "2026-11-01_090000.jpg", size=(400, 300))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.query = "كلمة لا تطابق شيئاً"
        instance._refresh_list()

        empty = instance.list_area.controls[0]
        button = next(
            node
            for node in _all_controls(empty)
            if isinstance(node, ft.TextButton) and node.content == "امسح البحث"
        )
        button.on_click(None)

        assert instance.query == ""
        assert instance.search_field.value == ""
        assert instance.grid.controls, "لم تعد الصور بعد مسح البحث"
        assert instance.list_area.controls[0] is not empty
    finally:
        instance.thumbs.stop()
        library.close()

def test_the_rescan_message_says_what_was_compared(app) -> None:
    """«لم يتغيّر منها شيء» ادّعاء عن المحتوى: يُقال ما قيس منه."""
    from core import ScanReport

    instance, page, _library = app
    instance._finish_rescan(ScanReport(checked=3, planned=3), "")

    said = page.dialogs[-1].content.value
    assert "لم يتغيّر منها شيء" in said
    assert "128" in said, "الرسالة لا تقول ما قورن"
    assert "كيلوبايت" in said

def test_the_empty_trash_and_dedupe_states_name_the_way_in(app) -> None:
    """«فارغة» وحدها لا تقول كيف تصل الصور إلى هناك ولا كيف تُكوَّن المجموعة."""
    instance, page, _library = app

    instance._trash_dialog()
    dialog = page.dialogs[-1]
    said = " ".join(_all_texts(dialog))
    assert "السلة فارغة" in said
    assert "يبقى قابلاً للاستعادة" in said

    instance._dedupe_scan()
    toast = page.dialogs[-1].content.value
    assert "لا توجد مجموعات تكرار" in toast
    assert "ربط كتكرار" in toast

def test_an_index_error_on_open_is_said_in_arabic(
    tmp_path: Path, monkeypatch
) -> None:
    """نص SQLite الإنجليزي لا يعبر إلى رسالة يقرأها المستخدم."""
    import re

    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    def boom(*args, **kwargs):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(settings_module, "Library", boom)
    try:
        instance._reload_library(tmp_path / "readonly")
        text = page.dialogs[-2].content.value
        assert "القرص ممتلئ" in text
        assert "فهرس المكتبة" in text
        assert re.search(r"[A-Za-z]", text) is None, text
    finally:
        instance.thumbs.stop()
        library.close()

def test_exporting_a_photo_that_vanished_names_it_and_the_way_out(
    tmp_path: Path,
) -> None:
    """الصورة اختفت قبل التصدير: السبب بالعربية، بلا مسار خام، ومع مخرج."""
    path = make_image(tmp_path / "Data" / "d" / "2026-11-04_090000.jpg", size=(400, 300))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        entry = library.all_entries()[0]
        # المسار الذي يعرفه الفهرس لم يوجد قط، كما لو أُعيد تسمية الملف في
        # المستكشف: لا نلمس ملفاً مفتوحاً ولا نسبق عاملاً يقرأ، فالاختبار يقيس
        # رسالة الاختفاء لا سباقاً مع نظام الملفات.
        entry.path = path.with_name("2026-11-04_090000-غائبة.jpg")

        report = library.export_entries([entry])
        assert report.failed == 1
        assert report.failure == "اختفى الملف أو المجلد"

        instance._export(entry, None)
        said = page.dialogs[-1].content.value
        # اسم الملف لا الاسم المعروض، كما في سجل الفشل
        assert Path(entry.rel_path).name in said
        assert "ملفها غائب من القرص" in said
        assert "أعد التحديث" in said
        assert str(path) not in said, "المسار الخام داخل جملة عربية"
    finally:
        instance.thumbs.stop()
        library.close()

def test_the_missing_photos_alert_offers_the_refresh_it_needs(app) -> None:
    """«ملفاتها مفقودة» بلا مخرج تترك المستخدم يبحث عن زر التحديث."""
    instance, _page, library = app
    entry = library.all_entries()[0]
    _mark_missing_in_index(library, entry.rel_path)
    instance.show_library()

    said = " ".join(_all_texts(instance.root.content))
    assert "مفقودة" in said
    assert "حدّث المكتبة" in said

    buttons = [
        control
        for control in _all_controls(instance.root.content)
        if isinstance(control, ft.TextButton) and control.content == "تحديث الآن"
    ]
    assert buttons, "لا زر للتحديث في التحذير"
    assert buttons[0].on_click is not None


def test_the_unavailable_folder_alert_isolates_the_path(app, monkeypatch) -> None:
    """مسار داخل جملة عربية يزحزح كلماتها: يُعزل كما في بقية الرسائل."""
    from core import isolate_ltr

    instance, _page, library = app
    # الغياب يُصنع على القرص لا بعلم في الذاكرة: التحذير صار يقيس المجلد عند
    # الرسم، لأن مجلداً أُعيد بعد غيابه كان التحذير يبقى عنه حتى يُفحص.
    import shutil

    shutil.rmtree(library.data_dir)
    instance.show_library()

    said = " ".join(_all_texts(instance.root.content))
    assert isolate_ltr(str(library.data_dir)) in said
