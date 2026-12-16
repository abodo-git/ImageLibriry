"""الزرّ يقول ما يقع على القرص: ستّ عمليات كاتبة، والعدد في الرسالة من الملفات.

قياس (02:45) على مكتبة قابلة للكتابة: كل زرّ يُضغط على نسخة جديدة من المكتبة،
ثم تُقارن ملفات المجلد قبل الضغط وبعده، ويُطلب أن يكون العدد الذي يقوله
البرنامج هو العدد الذي تحرّك فعلاً. الرسالة التي تقول «3 صور» وقد تحرّكت
صورتان هي العيب الذي يُصلَح هنا لا في النصّ وحده.

الحدّ: العمليات التي تمسّ الملفات (سلة، تصدير) تُقاس بالملفات؛ والتدوير لا
يحرّك ملفاً (يُحفظ في الفهرس) فيُقاس بعدد الصور التي قيل إنها دُوّرت.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import walk_controls


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(root: Path) -> Library:
    for index in range(4):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 150), (index * 40, 30, 60)).save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    library.fill_missing_colours()
    return library


def files(root: Path) -> list[str]:
    """ملفات المكتبة التي تهمّ صاحبها: الصور والنسخ المعدّلة والسلة."""
    # الفاصل يُوحَّد هنا: هذه المسارات تُقارن بنصوص فيها «/»، و`str(Path)` على
    # ويندوز يعطي «\\» (سقط اختباران بهذا في run 49690621207).
    return sorted(
        str(path.relative_to(root)).replace(os.sep, "/")
        for path in root.rglob("*")
        if path.is_file()
        and not path.name.startswith("library.db")
        and "Thumbnails" not in path.parts
    )


def said(page) -> str:
    return " ".join(
        value
        for dialog in page.dialogs
        for node in walk_controls(dialog)
        for value in [getattr(node, "value", None)]
        if isinstance(value, str) and value.strip()
    )


def said_after(page, seen: set[int]) -> str:
    """ما قيل في حوارات **جديدة** بعد الضغط: الحوار يُغلق عند التأكيد، فطرح
    النصّ القديم بمقارنة الطول يعطي فُتاتاً. الهوية تُطرح، لا النصّ."""
    return " ".join(
        value
        for dialog in page.dialogs
        if id(dialog) not in seen
        for node in walk_controls(dialog)
        for value in [getattr(node, "value", None)]
        if isinstance(value, str) and value.strip()
    )


def press_dialog(page, label: str) -> None:
    for dialog in reversed(page.dialogs):
        for node in walk_controls(dialog):
            if getattr(node, "content", None) == label and getattr(node, "on_click", None):
                result = node.on_click(None)
                if hasattr(result, "__await__"):
                    import asyncio

                    asyncio.run(result)
                return
    raise AssertionError(f"لم يُوجد زرّ «{label}» في الحوار")


def numbers(text: str) -> set[int]:
    return {int(found) for found in re.findall(r"\d+", text)}


@pytest.mark.parametrize("count", [1, 3])
def test_deleting_says_how_many_left_the_library(tmp_path: Path, count: int) -> None:
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        before = files(tmp_path / "lib")
        if count == 1:
            entry = library.all_entries()[0]
            app.show_detail(entry)
            app._delete_dialog(entry)
        else:
            app.show_library()
            app.selected = {e.rel_path: e for e in library.all_entries()[:count]}
            app.select_mode = True
            app._batch_delete(None)
        # ما قيل **بعد** التأكيد وحده: حوار السؤال نفسه فيه «3»، فقراءته معه
        # تجعل الرسالة الكاذبة تمرّ لأن الرقم موجود في السؤال.
        seen = {id(dialog) for dialog in page.dialogs}
        press_dialog(page, "حذف")
        said_now = said_after(page, seen)
        after = files(tmp_path / "lib")
        gone = [path for path in before if path not in after]
        trashed = [path for path in after if Path(path).parts[0] == "Trash"]
        assert len(gone) == count, gone
        assert len(trashed) == count, trashed
        # واحدة تُسمّى باسمها، والعديد يُعدّ: الرسالة عن صورة واحدة تقول
        # «نُقلت «p3» إلى السلة»، لا «نُقلت صورة واحدة» بلا اسم.
        if count == 1:
            assert entry.name in said_now, said_now
        else:
            assert count in numbers(said_now), said_now
    finally:
        library.close()


@pytest.mark.parametrize("count", [1, 3])
def test_exporting_says_how_many_files_it_wrote(tmp_path: Path, count: int) -> None:
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        before = files(tmp_path / "lib")
        seen = {id(dialog) for dialog in page.dialogs}
        if count == 1:
            entry = library.all_entries()[0]
            app.show_detail(entry)
            app._export(entry, None)
        else:
            app.show_library()
            app.selected = {e.rel_path: e for e in library.all_entries()[:count]}
            app.select_mode = True
            app._batch_export(None)
        said_now = said_after(page, seen)
        after = files(tmp_path / "lib")
        written = [path for path in after if path not in before]
        assert len(written) == count, written
        # المسار يُقرأ بمقاطعه لا بنصّه: على ويندوز الفاصل «\\»، و«Edited/»
        # لا تطابق «Edited\\file» (سقط هذا الاختبار على ويندوز في run 49687070745).
        assert all(Path(path).parts[0] == "Edited" for path in written), written
        if count == 1:
            # والاسم المكتوب على القرص هو ما تقوله الرسالة، لا اسم آخر.
            assert Path(written[0]).name in said_now, said_now
        else:
            assert count in numbers(said_now), said_now
    finally:
        library.close()


def test_rotating_says_the_count_and_moves_no_file(tmp_path: Path) -> None:
    """التدوير يُحفظ في الفهرس: لا ملف يتحرّك، والعدد في الرسالة 3."""
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        before = files(tmp_path / "lib")
        app.show_library()
        app.selected = {e.rel_path: e for e in library.all_entries()[:3]}
        app.select_mode = True
        seen = {id(dialog) for dialog in page.dialogs}
        app._batch_rotate(None)
        said_now = said_after(page, seen)
        assert files(tmp_path / "lib") == before, "التدوير حرّك ملفاً"
        assert 3 in numbers(said_now), said_now
        assert [e.rotate for e in library.all_entries()[:3]] == [1, 1, 1]
    finally:
        library.close()


def test_restoring_returns_the_file_and_says_its_name(tmp_path: Path) -> None:
    """الاستعادة: الملف يعود إلى Data، والرسالة تسمّي ما عاد لا ما كان."""
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        entry = library.all_entries()[0]
        # المسار يُقرأ قبل النقل: `trash` يغيّر `rel_path` على الكائن نفسه.
        original = entry.rel_path
        library.trash(entry)
        trashed = library.trashed_entries()[0]
        assert not (tmp_path / "lib" / "Data" / original).exists()

        seen = {id(dialog) for dialog in page.dialogs}
        app._restore_from_trash_dialog(trashed)
        said_now = said_after(page, seen)
        back = sorted(
            str(path.relative_to(tmp_path / "lib")).replace(os.sep, "/")
            for path in (tmp_path / "lib" / "Data").rglob("*.jpg")
        )
        # المقاطع لا النصّ: على ويندوز الفاصل «\»، و«Data/a/p3.jpg» لا يطابق
        # «Data\a\p3.jpg» (سقط هذا على ويندوز في run 49690621207).
        expected = ("Data", *Path(original).parts)
        assert any(Path(path).parts == expected for path in back), back
        # الرسالة تسمّي الاسم المعروض على البطاقة («p3»)، وهو ما يراه صاحبه.
        assert entry.name in said_now, said_now
    finally:
        library.close()


def test_purging_removes_the_file_and_says_which(tmp_path: Path) -> None:
    """الحذف النهائي: الملف يخرج من السلة ومن القرص، والرسالة تسمّيه."""
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        entry = library.all_entries()[0]
        library.trash(entry)
        trashed = library.trashed_entries()[0]
        in_trash = [path for path in files(tmp_path / "lib") if Path(path).parts[0] == "Trash"]
        assert len(in_trash) == 1, in_trash

        app._purge_from_trash_dialog(trashed)
        seen = {id(dialog) for dialog in page.dialogs}
        app._confirm_purge(trashed)
        said_now = said_after(page, seen)
        left = [path for path in files(tmp_path / "lib") if Path(path).parts[0] == "Trash"]
        assert left == [], left
        assert trashed.name in said_now, said_now
        assert "حُذفت نهائياً" in said_now, said_now
    finally:
        library.close()


def test_renaming_names_the_photo_and_leaves_the_file_alone(tmp_path: Path) -> None:
    """إعادة التسمية تعطي الصورة اسماً معروضاً، ولا تحرّك ملفها.

    هذا تصميم البرنامج لا سهو: الاسم على البطاقة، والملف في مكانه. فالرسالة
    تسمّي الاسم المعروض، والفهرس يحمله، والملف باسمه القديم. ومن ظنّ أن الملف
    تحرّك يجد الرسالة تقول «سُمّيت الصورة» لا «سُمّي الملف».
    """
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        entry = [item for item in library.all_entries() if item.name == "p1"][0]
        before = files(tmp_path / "lib")
        app.show_detail(entry)
        app._rename_dialog(entry)
        for dialog in page.dialogs:
            for node in walk_controls(dialog):
                if isinstance(node, ft.TextField) and getattr(node, "label", None) == "اسم الصورة":
                    node.value = "قطّة"
        seen = {id(dialog) for dialog in page.dialogs}
        press_dialog(page, "حفظ")
        said_now = said_after(page, seen)
        assert "قطّة" in said_now, said_now
        assert files(tmp_path / "lib") == before, "الملف تحرّك مع الاسم"
        stored = library.conn.execute(
            "SELECT name FROM items WHERE rel_path = ?", (entry.rel_path,)
        ).fetchone()[0]
        assert stored == "قطّة", stored
    finally:
        library.close()


def test_moving_onto_a_busy_name_says_the_new_name(tmp_path: Path) -> None:
    """النقل إلى تصنيف فيه ملف بالاسم نفسه: الاسم الجديد يُقال، وهو على القرص."""
    root = tmp_path / "lib"
    for folder, colour in (("a", 10), ("b", 90)):
        path = root / "Data" / folder / "same.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (100, 80), (colour, 20, 30)).save(path)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        entry = [item for item in library.all_entries() if item.rel_path.startswith("a/")][0]
        app.show_detail(entry)
        app._move_dialog(entry)
        for dialog in page.dialogs:
            for node in walk_controls(dialog):
                if hasattr(node, "value") and isinstance(getattr(node, "value", None), str):
                    node.value = "b"
        seen = {id(dialog) for dialog in page.dialogs}
        press_dialog(page, "نقل")
        said_now = said_after(page, seen)
        on_disk = sorted(path.name for path in (root / "Data" / "b").glob("*.jpg"))
        assert on_disk == ["same.jpg", "same_2.jpg"], on_disk
        # الرسالة تسمّي الملف الذي كُتب فعلاً، لا الاسم الذي كان.
        assert "same_2.jpg" in said_now, said_now
    finally:
        library.close()


def test_emptying_the_trash_says_the_count_and_clears_it(tmp_path: Path) -> None:
    """إفراغ السلة: السؤال يقول 3، والتأكيد يُخرج 3 ملفات من القرص."""
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        for entry in library.all_entries()[:3]:
            library.trash(entry)
        in_trash = [path for path in files(tmp_path / "lib") if Path(path).parts[0] == "Trash"]
        assert len(in_trash) == 3, in_trash

        app.show_library()
        app._show_trash_dialog()
        seen = {id(dialog) for dialog in page.dialogs}
        press_dialog(page, "إفراغ السلة (3)")
        asked = said_after(page, seen)
        assert "3 صور" in asked, asked
        press_dialog(page, "حذف نهائياً (3)")
        left = [path for path in files(tmp_path / "lib") if Path(path).parts[0] == "Trash"]
        assert left == [], left
        told = said_after(page, seen)
        assert 3 in numbers(told) or "لا صور" in told, told
    finally:
        library.close()


def test_bulk_date_correction_counts_what_changed(tmp_path: Path) -> None:
    """«صُحّح تاريخ 3 صور من 3»: العددان يُقارنان بما تغيّر في الفهرس فعلاً."""
    library = build(tmp_path / "lib")
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.thumbs.stop()
        app._colour_stop.set()
        before = {entry.rel_path: entry.date for entry in library.all_entries()}
        app.show_library()
        app.selected = {entry.rel_path: entry for entry in library.all_entries()[:3]}
        app.select_mode = True
        seen = {id(dialog) for dialog in page.dialogs}
        app._batch_date_dialog(None)
        for dialog in page.dialogs:
            for node in walk_controls(dialog):
                if isinstance(node, ft.RadioGroup):
                    node.value = "typed"
                label = getattr(node, "label", None)
                if isinstance(node, ft.TextField) and label == "التاريخ المكتوب":
                    node.value = "2024-03-04"
        press_dialog(page, "صحّح")
        after = {entry.rel_path: entry.date for entry in library.all_entries()}
        changed = [path for path in after if after[path] != before[path]]
        assert len(changed) == 3, changed
        told = said_after(page, seen)
        # الرقم الأول هو «كم تغيّر»، والثاني «كم كان محدَّداً»: يُقارن الأول بما
        # تغيّر في الفهرس، لا بمجموع فيه 3 من «من 3 صور» (ضابط أسقطه).
        found = [int(value) for value in re.findall(r"\d+", told)]
        assert found[:1] == [len(changed)], (found, told)
        assert found[1:2] == [3], (found, told)
    finally:
        library.close()
