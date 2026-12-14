"""التحديد لا يُمسح بتغيير العرض، والحذف عبر العروض يبقى قابلاً للتراجع.

كان `_refresh_list` يمسح التحديد، فكل كتابة في خانة البحث تُلقي عمل المستخدم:
يحدّد ما يجده، يكتب المصطلح التالي ليجد غيره، فيضيع ما حدّده بلا كلمة. والأسوأ
أن الحذف بعده ينفَّذ على مجموعة أصغر مما يظن.

الباب الآمن أن يُقال العدد كاملاً، ومنه كم صورة خارج ما يراه الآن، وأن يبقى
التراجع مستقلاً عن الفلتر النشط.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage, _all_controls

from core import Library
from main import ImageLibraryApp


def make_image(path: Path, color: tuple[int, int, int] = (30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), color).save(path, "JPEG", quality=85)
    return path


@pytest.fixture()
def app(tmp_path: Path):
    for index in range(4):
        name = f"2026-05-0{index + 1}_101010.jpg"
        make_image(tmp_path / "Data" / "d" / name, (10 * index, 40, 60))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    yield instance, page, library
    instance.thumbs.stop()
    library.close()


def test_undo_restores_photos_deleted_while_they_were_outside_the_view(app) -> None:
    """شرط البقاء: صورة حُذفت وهي خارج العرض الحالي تعود بالتراجع."""
    instance, _page, library = app
    entries = library.all_entries()
    inside, outside = entries[0], entries[-1]
    instance.selected = {inside.rel_path: inside, outside.rel_path: outside}
    # العرض الحالي لا يُبنى هنا: هذا الاختبار عن التراجع، لا عن الرسم
    instance.query = inside.rel_path.split("/")[-1][:10]

    # البناء لا يُرسم في صفحة اختبار: نعطّل إعادة الرسم ونقيس الاستعادة
    instance._refresh_list = lambda update=True: None

    report = library.trash_entries([inside, outside])
    assert report.trashed == 2
    assert inside.rel_path.startswith("Trash/") and outside.rel_path.startswith("Trash/")
    for entry in (inside, outside):
        assert not (library.data_dir / library.data_rel_path(entry.rel_path)).exists()

    # التراجع يُضغط بعد أن تغيّر العرض: لا يعتمد على الفلتر النشط
    instance.query = "شيء آخر تماماً"
    instance._undo_batch_trash(report.done)

    assert inside.path.exists(), "لم تعد الصورة التي كانت داخل العرض"
    assert outside.path.exists(), "لم تعد الصورة التي كانت خارجه"


class FakeGrid:
    """شبكة بلا صفحة: الاختبار عن التحديد لا عن الرسم."""

    def __init__(self) -> None:
        self.controls: list = []

    def update(self) -> None:
        pass


def test_typing_and_filtering_keep_the_selection(app) -> None:
    instance, _page, library = app
    instance.grid = FakeGrid()
    entries = library.all_entries()[:3]
    instance.selected = {entry.rel_path: entry for entry in entries}
    instance.select_mode = True

    instance.query = "2026-05"
    instance._refresh_list(update=False)
    assert len(instance.selected) == 3, "مسح البحثُ التحديد"

    instance.hide_duplicates = True
    instance._refresh_list(update=False)
    assert len(instance.selected) == 3, "مسح الفلترُ التحديد"


def test_the_bar_and_the_confirm_name_what_is_outside_the_view(app) -> None:
    instance, page, library = app
    instance.grid = FakeGrid()
    entries = library.all_entries()
    inside, outside = entries[0], entries[-1]
    instance.selected = {inside.rel_path: inside, outside.rel_path: outside}
    instance.select_mode = True
    instance.query = inside.rel_path.split("/")[-1][:10]

    assert instance._hidden_in_selection() == 1
    bar_texts = [
        node.value
        for node in _all_controls(instance._selection_bar())
        if isinstance(node, ft.Text)
    ]
    assert any("خارج هذا العرض" in text for text in bar_texts), bar_texts

    instance._batch_delete(None)
    said = page.dialogs[-1].content.value
    assert "خارج ما تراه الآن" in said, said


def test_the_delete_confirm_is_modal_so_its_count_cannot_go_stale(app) -> None:
    """العدد على التحذير صحيح فقط ما دام لا شيء خلفه يتغيّر.

    لو صار الحوار يُغلق بالنقر خارجه، لأمكن تغيير البحث أو التصنيف تحته، فيبقى
    العدد كما كان حين فُتح ويصير رقماً خاطئاً بلا كلمة تشرحه.
    """
    instance, page, library = app
    entry = library.all_entries()[0]
    instance.selected = {entry.rel_path: entry}
    instance.select_mode = True
    instance._batch_delete(None)
    assert page.dialogs[-1].modal is True, "حوار حذف غير حاجب: العدد قد يكذب"


def test_a_locked_index_does_not_stop_the_undo(app, monkeypatch) -> None:
    """قفلٌ عابر في الفهرس على صورة واحدة لا يُسقط التراجع كله بلا كلمة.

    قيس قبل التغيير: ثلاث صور، قفل على الثانية، فاستُعيدت واحدة وبقيت اثنتان
    في السلة، والاستثناء خرج من معالج الواجهة بلا رسالة.
    """
    instance, page, library = app
    entries = library.all_entries()[:3]
    instance._refresh_list = lambda update=True: None
    report = library.trash_entries(entries)
    assert report.trashed == 3

    real = Library.restore_from_trash
    calls = {"n": 0}

    def locked_on_the_second(self, entry):
        calls["n"] += 1
        if calls["n"] == 2:
            raise sqlite3.OperationalError("database is locked")
        return real(self, entry)

    monkeypatch.setattr(Library, "restore_from_trash", locked_on_the_second)
    instance._undo_batch_trash(report.done)
    monkeypatch.setattr(Library, "restore_from_trash", real)

    assert len(library.trashed_entries()) == 1, "توقف التراجع عند أول خطأ"
    said = " ".join(
        item.content.value
        for item in page.dialogs
        if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
    )
    assert "مشغول" in said, f"لم يُقل سبب تعذّر الصورة: {said!r}"
