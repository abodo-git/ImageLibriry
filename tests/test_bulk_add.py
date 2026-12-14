"""قاعدة: اختيار عدة صور من المنتقي يضيفها كلها، لا الأولى وحدها.

قيست العلّة في الكود: ``_on_add`` كان يطلب ``allow_multiple=False`` ثم يستعمل
``files[0]``، فالمنتقي نفسه لا يستطيع أن يعيد أكثر من ملف، ولو أعاد لما كان
هناك ما يقرأ الثاني. صاحب المكتبة كان يضيف صوره واحدة واحدة.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 90), color).save(path)
    return path


class FakePicker:
    """منتقي ملفات يعيد ما أُعطي له، ويسجّل كيف طُلب منه."""

    def __init__(self, files: list[Path]) -> None:
        self.files = files
        self.kwargs: dict = {}

    async def pick_files(self, **kwargs):
        self.kwargs = kwargs
        return [SimpleNamespace(path=str(path)) for path in self.files]


def build(tmp_path: Path, files: list[Path]):
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.show_library()
    picker = FakePicker(files)
    app.file_picker = picker
    return app, library, picker


def test_choosing_three_photos_adds_three(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    files = [make_image(tmp_path / "src" / f"p{i}.jpg", (i * 30, 60, 90)) for i in range(3)]
    app, library, picker = build(tmp_path, files)
    try:
        asyncio.run(app._on_add(None))
        assert picker.kwargs.get("allow_multiple") is True, "المنتقي ما زال يطلب ملفاً واحداً"
        assert library.count("ok") == 3
        assert app._loaded == 3
        # والعدد ليس بديلاً عن الملفات: صفّ قد يوجد بلا ملف، فتُقاس العاقبة
        # على القرص - ثلاثة ملفات في Data بأسمائها.
        on_disk = sorted(
            path.name
            for path in (tmp_path / "lib" / "Data").rglob("*.jpg")
            if path.is_file()
        )
        assert len(on_disk) == 3, on_disk
        assert {entry.path.name for entry in library.all_entries()} == set(on_disk)
    finally:
        app.thumbs.stop()
        library.close()


def test_the_same_three_through_a_single_file_path_add_one(tmp_path: Path, monkeypatch) -> None:
    """الحارس يمسك العلّة: سلوك "الملف الأول فقط" يفشل هذا الاختبار."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    files = [make_image(tmp_path / "src" / f"p{i}.jpg", (i * 30, 60, 90)) for i in range(3)]
    app, library, _picker = build(tmp_path, files)
    real = library.import_files
    # نُعيد الشكل القديم: أول ملف فقط يُمرَّر إلى مسار الاستيراد.
    library.import_files = lambda paths, **kw: real(list(paths)[:1], **kw)  # type: ignore[method-assign]
    try:
        asyncio.run(app._on_add(None))
        assert library.count("ok") == 1, "لو مرّت الثلاثة لكان الحارس بلا أسنان"
    finally:
        app.thumbs.stop()
        library.close()


def test_one_photo_still_opens_the_add_form(tmp_path: Path, monkeypatch) -> None:
    """الاختيار المفرد يبقى على نموذجه: الاسم والتاريخ يُحرَّران قبل الإضافة."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    files = [make_image(tmp_path / "src" / "one.jpg")]
    app, library, _picker = build(tmp_path, files)
    try:
        asyncio.run(app._on_add(None))
        assert library.count("ok") == 0, "أُضيفت بلا نموذج"
        assert app.page.dialogs, "لم يُفتح نموذج الإضافة"
    finally:
        app.thumbs.stop()
        library.close()
