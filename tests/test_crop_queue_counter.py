"""قاعدة: قص مجموعة يقول أي صورة من كم، لا يترك المستخدم يعدّ من ذاكرته.

قيست العلّة قبل الإصلاح: تحديد خمس صور ثم «قص» يفتح شاشة القص على الأولى،
وفيها «قص الصورة المصغرة» و«اسحب على الصورة لتحديد المنطقة» فقط - لا شيء يقول
1 من 5 - والباقي في الطابور صامت. من يقصّ عشرين صورة كان يعدّها بنفسه.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(30, 60, 90), size=(160, 120)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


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


def five_photos(tmp_path: Path) -> Library:
    for index in range(5):
        make_image(tmp_path / "Data" / "d" / f"2026-03-{index + 1:02d}_090000.jpg")
    return Library(root=tmp_path, scan_now=True)


def select_all(instance, library: Library) -> None:
    instance._on_toggle_select_mode(None)
    for entry in library.all_entries():
        instance._on_card_click(entry)


def test_the_crop_screen_says_which_photo_of_how_many(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = five_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        select_all(instance, library)
        instance._batch_crop(None)

        said = texts_of(instance.root.content)
        assert "1 من 5" in said, said
        assert len(instance.crop_queue) == 4

        # الصورة التالية في الطابور: العدّاد يتقدّم
        instance._advance_crop_queue()
        said = texts_of(instance.root.content)
        assert "2 من 5" in said, said
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_single_crop_has_no_group_counter(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = five_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        instance.show_crop(library.all_entries()[0], return_to_detail=False)
        said = texts_of(instance.root.content)
        assert "المجموعة" not in said
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_counter_is_gone_when_the_queue_ends(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = five_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.show_library()
        select_all(instance, library)
        instance._batch_crop(None)
        for _ in range(4):
            instance._advance_crop_queue()
        assert instance.crop_queue == []
        assert "المجموعة" not in texts_of(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()
