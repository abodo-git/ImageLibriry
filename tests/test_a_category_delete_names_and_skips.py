"""قاعدة: حذف التصنيف يسمّي الفاشل، ويتخطّى الغائب ويقول.

قيس قبل الإصلاح (16:42) على تصنيف فيه ثلاث صور إحداها ملفها غائب:
«نُقلت صورتان إلى السلة، وتُسترجع من «السلة» في الشريط الجانبي، وتعذّرت صورة
واحدة: اختفى الملف أو المجلد». عيبان في سطر واحد:
- الغائب عُدّ **فاشلاً** («تعذّرت» توحي بمحاولة وقعت)، وهو عند التدوير والتصدير
  والحذف المحدَّد **يُتخطّى ويُسمّى**؛ و`trash_entries` كان يُحصيه فاشلاً لأن
  الفصل كان في الشاشات وحدها.
- والصورة التي فشلت فعلاً **لم تُسمَّ**، والتقرير يعرف اسمها (`failure_name`).
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library
from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    folder = root / "Data" / "رحلة"
    folder.mkdir(parents=True)
    for index in (1, 2, 3):
        Image.new("RGB", (80, 60), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    library = Library(root=root, scan_now=True)
    return library


def with_app(library: Library):
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app


def test_a_gone_file_is_skipped_and_named_not_counted_as_failed(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    app = with_app(library)
    try:
        victim = library.all_entries()[0]
        victim.path.unlink()

        line = app._delete_category_now("رحلة")

        assert "نُقلت صورتان إلى السلة" in line, line
        assert "تعذّرت" not in line, f"الغائب عُدّ فاشلاً: {line}"
        assert GONE_FILE in line, line
        assert victim.name in line, line
        # والمقيس على القرص: صورتان في السلة، وصفّ الغائب ما زال كما هو.
        assert library.count("trashed") == 2
        assert library.entries[victim.rel_path].status == "ok"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_real_failure_is_named(tmp_path: Path, monkeypatch) -> None:
    library = make_library(tmp_path)
    app = with_app(library)
    try:
        victim = library.all_entries()[0]
        real = library.trash

        def flaky(entry):
            if entry.rel_path == victim.rel_path:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(entry)

        monkeypatch.setattr(library, "trash", flaky)
        line = app._delete_category_now("رحلة")

        assert "تعذّرت صورة واحدة" in line, line
        assert victim.name in line, f"الفاشل لم يُسمَّ: {line}"
        assert "القرص ممتلئ" in line, line
        assert library.count("trashed") == 2
    finally:
        app.thumbs.stop()
        library.close()
