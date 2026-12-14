"""إعادة القراءة تقول ما فعلته فعلاً: قرأت كم، وتغيّر كم.

قيست قبل الإصلاح: كل حال كان لها سطرها — «تغيّر محتوى 3 في أول 128 كيلوبايت…»
بلا كم قُرئ، و«أضيفت صورة واحدة» بلا الاثنين. ومن قرأ «تغيّر 3» لا يعرف أغيّر
ثلاثاً من عشرة أم من مئة ألف، ولا هل قرأ الباقي.
"""

from __future__ import annotations

import os
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_three(tmp_path: Path) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True, exist_ok=True)
    for index in (1, 2, 3):
        Image.new("RGB", (200, 150), (index * 60, 40, 20)).save(folder / f"p{index}.jpg")
    library = Library(root=tmp_path, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def run_rescan(app, library) -> str:
    report = library.rescan_from_disk()
    return app._rescan_result(report)


def test_the_line_always_says_how_many_were_read(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        said = run_rescan(app, library)
        assert "قُرئت" in said, said
        assert "3 صور" in said, said
        assert "لم يتغيّر" in said, said

        # صورة يتغيّر محتواها ويبقى حجمها: بايت واحد في وسط الملف، والطابع
        # الزمني يُعاد إلى القديم — فالفحص الرخيص لا يراها، وهذه تراها.
        target = library.entries["a/p1.jpg"].path
        size = target.stat().st_size
        before = target.stat().st_mtime
        data = bytearray(target.read_bytes())
        middle = len(data) // 2
        data[middle] = (data[middle] + 1) % 256
        target.write_bytes(bytes(data))
        os.utime(target, (before, before))
        assert target.stat().st_size == size
        said = run_rescan(app, library)
        assert "قُرئت" in said and "3 صور" in said, said
        assert "تغيّر محتوى" in said, said
        assert "صورة واحدة" in said, said
    finally:
        library.close()


def test_a_new_file_is_named_with_the_read_count(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        Image.new("RGB", (200, 150), (200, 10, 10)).save(
            library.data_dir / "a" / "p4.jpg"
        )
        said = run_rescan(app, library)
        assert "قُرئت" in said, said
        assert "أُضيفت صورة واحدة" in said, said
        # ولا يقول «لم يتغيّر شيء» وقد أضاف.
        assert "لم يتغيّر" not in said, said
    finally:
        library.close()
