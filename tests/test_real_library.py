"""مكتبة حقيقية: صور لا تفتح، أسماء عربية، قياسات غريبة، وفهرس مقفل.

الاختبارات الأخرى تبني صوراً اصطناعية صغيرة نظيفة. هذا الملف يبني ما يجده
المستخدم على قرصه: صورة تالفة، وأخرى قنبلة فك ضغط، وأسماء عربية، وقياسات
شاذة، وفهرساً يفتحه برنامج آخر. العطل الذي لا يظهر إلا على مكتبة حقيقية هو
العطل الذي يصل إلى المستخدم.
"""

from __future__ import annotations

import sqlite3
import struct
import time
import zlib
from pathlib import Path

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library
from thumbs import ThumbWorker


def make_image(path: Path, size=(800, 600), color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def bomb_png(path: Path, width: int = 60000, height: int = 60000) -> Path:
    """PNG صغيرة الحجم تعلن قياساً هائلاً: Pillow يرفضها كقنبلة فك ضغط."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00" * 4))
        + chunk(b"IEND", b"")
    )
    return path


def wait_until(predicate, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_an_image_that_cannot_be_decoded_does_not_stop_the_worker(
    tmp_path: Path,
) -> None:
    """عامل واحد يخدم المكتبة كلها: صورة مستحيلة تُسجَّل ولا تُوقفه."""
    data = tmp_path / "Data" / "d"
    make_image(data / "2026-01-01_010101.jpg")
    make_image(data / "2026-01-02_010101.jpg", color=(90, 20, 20))
    bomb_png(data / "2026-01-03_010101.png")
    (data / "2026-01-04_010101.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"garbage" * 100)

    library = Library(root=tmp_path)
    made: list[str] = []
    worker = ThumbWorker(library, on_ready=lambda entry: made.append(entry.rel_path))
    worker.start()
    try:
        assert wait_until(lambda: worker.made + worker.failed >= 4)
    finally:
        worker.stop()

    assert len(made) == 2  # الصورتان السليمتان فقط
    assert worker.failed == 2  # القنبلة والملف التالف، والخيط ما زال حياً
    # ولا يبقى عدّاد "جاري تجهيز المصغرات" عالقاً على صورة لا تُصنع أبداً
    assert library.summary_counts()["pending"] == 0
    library.close()


def test_arabic_names_are_indexed_and_exported_with_the_suffix(tmp_path: Path) -> None:
    image = make_image(tmp_path / "Data" / "طبيعة" / "جبال الألب" / "صورة الغروب.jpg")
    library = Library(root=tmp_path)
    entry = library.entry_for_path(image)
    assert entry is not None
    assert entry.rel_path == "طبيعة/جبال الألب/صورة الغروب.jpg"

    out = library.export_entry(entry)
    assert out.parent == tmp_path / "Edited"
    assert out.name == "صورة الغروب-edited.jpg"
    assert out.exists()
    assert image.exists()  # الأصل لم يُمسّ
    library.close()


def test_extreme_aspect_ratios_still_get_a_thumbnail(tmp_path: Path) -> None:
    data = tmp_path / "Data" / "d"
    make_image(data / "عريضة.jpg", (4000, 4))
    make_image(data / "طويلة.jpg", (4, 3000))
    library = Library(root=tmp_path)
    for entry in library.all_entries():
        assert library.ensure_thumbnail(entry) is not None, entry.rel_path
    library.close()


def test_a_file_with_no_extension_is_left_out_of_the_index(tmp_path: Path) -> None:
    """سلوك مقصود: الفهرس يتبع امتدادات الصور المعروفة فقط."""
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True)
    (folder / "بلا امتداد").write_bytes(b"not an image")
    library = Library(root=tmp_path)
    assert library.count() == 0
    library.close()


def test_a_locked_index_is_named_and_can_be_retried(
    tmp_path: Path, monkeypatch
) -> None:
    """فهرس يفتحه برنامج آخر: لا يُبدَّل بمكتبة أخرى بصمت، ويُعاد فتحه بزر."""
    root = tmp_path / "lib"
    root.mkdir()
    Library(root=root).close()

    # البديل يقبل وسيط ``problems`` الذي صار للدالة الحقيقية.
    monkeypatch.setattr(
        app_module, "load_library_root", lambda default, **_kwargs: root
    )
    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path / "app")
    (tmp_path / "app").mkdir()

    blocker = sqlite3.connect(root / "library.db", timeout=1, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    blocker.execute("UPDATE items SET name = name")
    page = FakePage()
    started = time.monotonic()
    instance = app_module.ImageLibraryApp(page, auto_scan=False)
    try:
        assert time.monotonic() - started < 8  # لا تجميد عشر ثوانٍ
        assert instance._startup_error and str(root) in instance._startup_error
        assert instance.library.root == tmp_path / "app"
        dialog = page.dialogs[-1]
        labels = [
            action.content
            for action in dialog.actions
            if isinstance(action.content, str)
        ]
        assert "إعادة المحاولة" in labels
        # والسبب مكتوب داخل الحوار، لا على الزر وحده
        body = " ".join(
            control.value
            for control in dialog.content.controls
            if isinstance(control, ft.Text)
        )
        # الاختبار كان يثبّت النص الإنجليزي الخام في الرسالة العربية؛
        # صار يثبّت السبب بالعربية، ويمنع عودة النص الخام.
        assert "فهرس المكتبة مشغول" in body
        assert "database is locked" not in body

        blocker.execute("ROLLBACK")
        blocker.close()
        instance._retry_library(root)
        assert instance.library.root == root
        assert instance._startup_error is None
        assert instance._failed_root is None
    finally:
        instance.thumbs.stop()
        instance.library.close()
