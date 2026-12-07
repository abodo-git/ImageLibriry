"""اختبارات مسارات الواجهة: الحذف والتراجع، والسلة، وقفل النسخة الواحدة."""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image

import main as app_module
from core import Library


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


def make_image(path: Path, color=(30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 400), color).save(path)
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
    assert not entry.path.exists()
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
        results = {tuple(group): (True, [])}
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
        instance._show_dedupe_review({group: (False, list(group))})
        dialog = page.dialogs[-1]
        assert dialog.title.value == "لا نسخ متطابقة"
        assert [a for a in dialog.actions if isinstance(a, ft.FilledButton)] == []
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
        assert "2" in confirm_dialog.content.value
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
