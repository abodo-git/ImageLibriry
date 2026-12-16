"""زرّ «انسخ المكتبة إلى مجلد» يقول ما نُسخ فعلًا، ولا يعد بما لم يُنسخ.

الطريق الثاني للخروج من «للقراءة فقط» كان جملة: «انسخ مجلد المكتبة بنفسك».
هذا الزرّ يفعله، وهذه الاختبارات تقيس عاقبته على القرص لا كلامه: النسخة تُفتح
للكتابة، وفيها ما في الأصل من صور، والجملة التي يقرأها صاحب المكتبة تحمل
الأعداد الحقيقية.

ويُقاس ما لا يُنسخ أيضاً: المصغرات مشتقة من الصور، فغيابها من النسخة مذكور
لا صامت. والإيقاف في المنتصف يُقال بعدده («بعد 2 من 5»)، لا كأنه تمّ.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

import core
from core import Library


def build(root: Path) -> Library:
    """مكتبة فيها صورتان في مجلد، وواحدة في الجذر، وملف معدّل، وسلة."""
    (root / "Data" / "سفر").mkdir(parents=True)
    for name, color in (("a.jpg", (10, 20, 30)), ("b.jpg", (40, 50, 60))):
        Image.new("RGB", (60, 40), color).save(root / "Data" / "سفر" / name)
    Image.new("RGB", (60, 40), (70, 80, 90)).save(root / "Data" / "c.jpg")
    (root / "Edited").mkdir()
    Image.new("RGB", (30, 20), (90, 10, 10)).save(root / "Edited" / "a-edited.jpg")
    (root / "Trash").mkdir()
    Image.new("RGB", (30, 20), (5, 5, 5)).save(root / "Trash" / "old.jpg")
    (root / "Thumbnails").mkdir()
    Image.new("RGB", (8, 8), (200, 200, 200)).save(root / "Thumbnails" / "a.jpg")
    library = Library(root=root, scan_now=False)
    library.scan()
    return library


def files_under(path: Path) -> list[Path]:
    return sorted(p for p in path.rglob("*") if p.is_file())


def test_the_copy_opens_for_writing_and_holds_the_photos(tmp_path: Path) -> None:
    library = build(tmp_path / "lib")
    destination = tmp_path / "copy"
    try:
        report = library.copy_to(destination)
    finally:
        library.close()

    copied_photos = files_under(destination / "Data")
    assert len(copied_photos) == 3, [p.name for p in copied_photos]
    # البايتات كما هي، لا أسماء ولا أعداد فقط.
    for original in files_under(tmp_path / "lib" / "Data"):
        mirror = destination / original.relative_to(tmp_path / "lib")
        assert mirror.read_bytes() == original.read_bytes(), original
    assert (destination / "Edited" / "a-edited.jpg").is_file()
    assert (destination / "Trash" / "old.jpg").is_file()
    # المصغرات مشتقة: لا تُنسخ، والجملة تقول ذلك.
    assert not (destination / "Thumbnails").exists()
    assert report["skipped"] == ["Thumbnails"]

    reopened = Library(root=destination, scan_now=False)
    try:
        assert reopened.read_only is False, "النسخة لا تُفتح للكتابة"
        assert len(reopened.all_entries()) == 3
    finally:
        reopened.close()


def test_the_report_matches_the_disk(tmp_path: Path) -> None:
    """الأرقام في التقرير تُقاس من القرص، فلا تقول الجملة أكثر مما وقع."""
    library = build(tmp_path / "lib")
    destination = tmp_path / "copy"
    try:
        report = library.copy_to(destination)
    finally:
        library.close()

    on_disk = [p for p in files_under(destination) if p.name != "library.db"]
    assert report["photos"] == 3, report
    assert report["other_files"] == len(on_disk) - 3, (report, len(on_disk))
    assert report["bytes"] == sum(p.stat().st_size for p in on_disk), report
    assert report["db_copied"] is True
    assert report["stopped"] is False
    assert report["failures"] == []

    said = core.copy_report_text(report)
    assert "3 صور" in said, said
    assert str(destination) in said, said
    assert "المصغرات" in said, said
    assert "الصور الأصلية لم تُمسّ" in said, said


def test_a_folder_that_is_already_a_library_is_refused(tmp_path: Path) -> None:
    library = build(tmp_path / "lib")
    other = build(tmp_path / "other")
    try:
        with pytest.raises(core.UserFacingError) as caught:
            library.copy_to(tmp_path / "other")
        assert "فيه مكتبة بالفعل" in str(caught.value), caught.value
        # ولم يُكتب فوق شيء: صور المكتبة الأخرى كما هي.
        assert len(files_under(tmp_path / "other" / "Data")) == 3
    finally:
        library.close()
        other.close()


def test_copying_into_the_library_itself_is_refused(tmp_path: Path) -> None:
    library = build(tmp_path / "lib")
    try:
        for target in (tmp_path / "lib", tmp_path / "lib" / "inner", tmp_path):
            with pytest.raises(core.UserFacingError) as caught:
                library.copy_to(target)
            assert "اختر مجلداً آخر" in str(caught.value), (target, caught.value)
    finally:
        library.close()


def test_stopping_says_how_far_it_got(tmp_path: Path) -> None:
    library = build(tmp_path / "lib")
    destination = tmp_path / "copy"
    seen: list[int] = []

    def stop_after_two() -> bool:
        return len(seen) >= 2

    try:
        report = library.copy_to(
            destination,
            progress=lambda done, total, label: seen.append(done),
            should_stop=stop_after_two,
        )
    finally:
        library.close()

    assert report["stopped"] is True
    assert report["photos"] + report["other_files"] == 2, report
    assert report["total_files"] > 2, report
    # الفهرس لا يُنسخ بعد إيقاف: نسخة ناقصة بفهرس كامل تكذب على من يفتحها.
    assert report["db_copied"] is False
    said = core.copy_report_text(report)
    assert said.startswith("أُوقف النسخ بعد 2 من"), said
    assert "وتعذّر نسخ الفهرس" in said, said


def test_a_file_that_cannot_be_read_is_named(tmp_path: Path, monkeypatch) -> None:
    """ملف تعذّرت قراءته: يُسمّى بسببه، والبقية تُنسخ، والجملة تقول العدد.

    العطل يُحقن على ``shutil.copy2`` لا بصلاحية ملف: ويندوز لا يمنع القراءة
    بـ``chmod 000``، فالاختبار الذي يعتمد عليها يمرّ هناك على مكتبة كاملة
    ويسقط في CI (قيس: run 49674927496، «failures: []»). والحقن يقع على المسار
    نفسه الذي يسلكه القرص: ``except OSError`` حول النسخة الواحدة.
    """
    library = build(tmp_path / "lib")
    real_copy = shutil.copy2

    def refuse_one(source, target, **kwargs):
        if Path(source).name == "b.jpg":
            raise PermissionError(13, "denied", str(source))
        return real_copy(source, target, **kwargs)

    monkeypatch.setattr(shutil, "copy2", refuse_one)
    try:
        report = library.copy_to(tmp_path / "copy")
    finally:
        library.close()

    assert [name for name, _reason in report["failures"]] == ["Data/سفر/b.jpg"], report
    assert report["photos"] == 2, report
    said = core.copy_report_text(report)
    assert "وتعذّر نسخ ملف واحد" in said, said
    assert "b.jpg" in said, said


@pytest.mark.skipif(
    sys.platform.startswith("win"), reason="ويندوز لا يمنع القراءة بـchmod 000"
)
def test_a_real_unreadable_file_on_disk_is_named(tmp_path: Path) -> None:
    """والعطل الحقيقي على القرص يُقاس على لينكس: نفس المسار، بلا حقن."""
    library = build(tmp_path / "lib")
    blocked = tmp_path / "lib" / "Data" / "سفر" / "b.jpg"
    os.chmod(blocked, 0o000)
    try:
        report = library.copy_to(tmp_path / "copy")
    finally:
        os.chmod(blocked, 0o644)
        library.close()

    assert [name for name, _reason in report["failures"]] == ["Data/سفر/b.jpg"], report
    assert report["photos"] == 2, report


# -- الزرّ على الشاشة ----------------------------------------------------


class PickerGives:
    """منتقي مجلدات يعيد مجلداً واحداً، كما يفعل المنتقي الحقيقي."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    async def get_directory_path(self, **_kwargs):
        return str(self.folder)


class PickerMissing:
    """بيئة بلا نافذة اختيار: المنتقي يرفع، والشاشة تقول ذلك."""

    async def get_directory_path(self, **_kwargs):
        raise RuntimeError("no portal")


def readonly_library(root: Path) -> Path:
    """مكتبة بفهرس لا يُكتب عليه: الحالة التي يظهر فيها الزرّ."""
    (root / "Data" / "d").mkdir(parents=True)
    for index in range(3):
        Image.new("RGB", (60, 40), (10 + index * 40, 20, 30)).save(
            root / "Data" / "d" / f"a{index}.jpg"
        )
    # المصغرات موجودة في كل مكتبة استُعملت: تُقاس هنا لأنها لا تُنسخ.
    (root / "Thumbnails").mkdir()
    Image.new("RGB", (8, 8), (200, 200, 200)).save(root / "Thumbnails" / "a.jpg")
    library = Library(root=root, scan_now=True)
    library.close()
    for path in root.glob("library.db*"):
        os.chmod(path, 0o444)
    return root


def test_the_red_strip_offers_the_copy(tmp_path: Path, monkeypatch) -> None:
    import flet as ft
    from test_rotate_batch import FakePage

    import main as app_module

    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    root = readonly_library(tmp_path / "lib")
    library = Library(root=root, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        assert library.read_only is True
        texts: list[str] = []
        buttons: list[str] = []
        stack = list(instance._build_alerts())
        while stack:
            node = stack.pop()
            if isinstance(node, ft.Text) and node.value:
                texts.append(node.value)
            if isinstance(node, ft.TextButton) and isinstance(node.content, str):
                buttons.append(node.content)
            for attr in ("content", "controls", "actions"):
                child = getattr(node, attr, None)
                if isinstance(child, list):
                    stack.extend(child)
                elif child is not None and not isinstance(child, str):
                    stack.append(child)
        assert "انسخ المكتبة إلى مجلد" in buttons, buttons
        assert "ابنِ فهرساً جديداً" in buttons, buttons
    finally:
        library.close()
        for path in root.glob("library.db*"):
            os.chmod(path, 0o644)


def test_pressing_the_copy_says_the_numbers_it_wrote(tmp_path: Path, monkeypatch) -> None:
    """الضغط ينسخ فعلًا، والحوار يحمل أرقام القرص لا تقديراً."""
    import asyncio

    import flet as ft
    from test_rotate_batch import FakePage

    import main as app_module

    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    root = readonly_library(tmp_path / "lib")
    destination = tmp_path / "copy"
    library = Library(root=root, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        instance.file_picker = PickerGives(destination)
        asyncio.run(instance._copy_library_to_folder(None))

        assert len(files_under(destination / "Data")) == 3
        dialog = page.dialogs[-1]
        assert isinstance(dialog, ft.AlertDialog)
        said = dialog.content.value
        assert "3 صور" in said, said
        assert str(destination) in said, said
        assert "المصغرات" in said, said
    finally:
        library.close()
        for path in root.glob("library.db*"):
            os.chmod(path, 0o644)


def test_a_missing_picker_says_so_and_copies_nothing(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    import flet as ft
    from test_rotate_batch import FakePage

    import main as app_module

    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    root = readonly_library(tmp_path / "lib")
    library = Library(root=root, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        instance.file_picker = PickerMissing()
        asyncio.run(instance._copy_library_to_folder(None))
        dialog = page.dialogs[-1]
        body = " ".join(
            control.value
            for control in getattr(dialog.content, "controls", [])
            if isinstance(control, ft.Text) and control.value
        ) or getattr(dialog.content, "value", "")
        assert "لم تُفتح نافذة اختيار المجلدات" in body, body
        assert not (tmp_path / "copy").exists()
    finally:
        library.close()
        for path in root.glob("library.db*"):
            os.chmod(path, 0o644)


def test_the_copy_queues_the_thumbnails_it_did_not_copy(tmp_path: Path) -> None:
    """«تُبنى عند أول عرض» جملة لا بد أن تصدق: النسخة تطلب بناءها فعلاً.

    قيس قبل الإصلاح (02:20): النسخة فيها **0** ملف مصغرة و**5** مؤشرات تقول
    «لها مصغرة»، و`next_missing_thumbs` يعيد **0** لأن الصفّ مؤشَّر. فالشبكة
    تبقى بلا صور مصغّرة إلى الأبد، ولا شيء يبنيها - والجملة تقول إنها تُبنى.
    فالمؤشرات المشتقة تُصفَّر في النسخة، والبناء يقع عند أول فتح.
    """
    library = build(tmp_path / "lib")
    destination = tmp_path / "copy"
    try:
        while library.fill_missing_thumbs(50):
            pass
        assert list((tmp_path / "lib" / "Thumbnails").rglob("*.jpg")), "لا مصغرة في الأصل"
        report = library.copy_to(destination)
    finally:
        library.close()

    assert report["skipped"] == ["Thumbnails"]
    assert not list((destination / "Thumbnails").rglob("*.jpg")), "نُسخت مصغرات"
    copy = Library(root=destination, scan_now=False)
    try:
        pending = copy.next_missing_thumbs(100)
        assert len(pending) == report["photos"], (len(pending), report["photos"])
        while copy.fill_missing_thumbs(50):
            pass
        assert list((destination / "Thumbnails").rglob("*.jpg")), "لم تُبنَ مصغرة"
    finally:
        copy.close()
