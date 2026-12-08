"""قاعدة: عند التكبير السحب يحرّك الصورة، وعند 1x يحرّك الإطار.

الصورة المكبّرة لا بديل لتحريكها، والإطار له بديل (مقابضه)، فالسحب داخل
الإطار عند 4x يحريك الصورة ولا يمسّ ما سيُحفظ. وعند 1x تبقى القاعدة القديمة
كما هي: السحب داخل الإطار يحرّكه، فلا تصل القاعدة الجديدة إلى التكبير 1x.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def crop_screen(tmp_path: Path):
    data = tmp_path / "Data" / "d"
    data.mkdir(parents=True)
    Image.new("RGB", (1200, 900), (200, 100, 60)).save(
        data / "2026-09-02_101010.jpg", quality=90
    )
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.show_library()
    app.show_crop(library.all_entries()[0], return_to_detail=False)
    return app


def drag(app, start: tuple[float, float], end: tuple[float, float]) -> None:
    app._crop_pan_start(SimpleNamespace(local_position=SimpleNamespace(x=start[0], y=start[1])))
    app._crop_pan_update(SimpleNamespace(local_position=SimpleNamespace(x=end[0], y=end[1])))
    app._crop_pan_end(None)


def test_a_drag_inside_pans_at_zoom_and_leaves_the_box_alone(tmp_path: Path) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    box_before = app._box
    offset_before = tuple(app._offset)
    width, height = app._viewport
    drag(app, (width / 2, height / 2), (width / 2 - 60, height / 2 - 40))
    assert tuple(app._offset) != offset_before, "الصورة لم تتحرك"
    assert app._box == box_before, "الإطار تغيّر والسحب كان لتحريك الصورة"


def test_a_drag_inside_still_moves_the_box_at_one_to_one(tmp_path: Path) -> None:
    app = crop_screen(tmp_path)
    assert app._zoom == 1.0
    app._box = (0.2, 0.2, 0.6, 0.6)
    box_before = app._box
    offset_before = tuple(app._offset)
    width, height = app._viewport
    drag(app, (width * 0.4, height * 0.4), (width * 0.4 + 40, height * 0.4 + 30))
    assert app._box != box_before, "الإطار لم يتحرك عند 1x"
    assert tuple(app._offset) == offset_before, "تحركت الصورة عند 1x"


def test_the_hint_says_which_drag_does_what_at_each_zoom(tmp_path: Path) -> None:
    app = crop_screen(tmp_path)
    at_one = app._hint_text()
    app._zoom_to(4.0, (0.5, 0.5))
    zoomed = app._hint_text()
    assert at_one != zoomed, "السطر يقول الشيء نفسه في الحالتين"
    assert "تحريك الصورة" in zoomed
    assert "تحريكه" in at_one
