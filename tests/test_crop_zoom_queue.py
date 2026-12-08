"""قاعدة: التكبير يتبع الصورة التالية في قص المجموعة إن كانت بالحجم نفسه.

من يقصّ دفعة إطارات من الكاميرا نفسها يكبّر مرة واحدة، لا مرة لكل صورة. ولأن
التكبير والإزاحة يُعبَّر عنهما بإحداثيات الصورة، فتكبير محفوظ على صورة أخرى
الحجم يقع على موضع لا يعني شيئاً فيها: يعود إلى 1x عند اختلاف الحجم.

يُقاس عند 1x وعند 4x، وبصورتين بالحجم نفسه وصورتين بحجمين مختلفين - لأن
الحالة التي لا يفعل فيها الشيء شيئاً (1x، والمقاس نفسه) تمرّ وحدها. ويُقاس
أيضاً أن الفتح من المكتبة ليس خطوة في طابور: التكبير يتبع الصورة التالية في
مجموعة، ولا يُورَّث لفتح جديد.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

BIG = (1200, 900)
SMALL = (400, 300)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_four(tmp_path: Path) -> Library:
    data = tmp_path / "Data" / "d"
    data.mkdir(parents=True)
    for index, size in enumerate((BIG, BIG, SMALL, SMALL), start=1):
        Image.new("RGB", size, (200, 100, 60)).save(
            data / f"2026-09-0{index}_101010.jpg", quality=90
        )
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def pixels(entry) -> tuple[int, int]:
    with Image.open(entry.path) as image:
        return image.size


def by_size(library: Library) -> dict[tuple[int, int], list]:
    """الصور مجمّعة بمقاسها المقروء من الملف، لا بترتيب المكتبة."""
    groups: dict[tuple[int, int], list] = {}
    for entry in library.all_entries():
        groups.setdefault(pixels(entry), []).append(entry)
    return groups


def open_app(library: Library):
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.show_library()
    return app


def start_queue(tmp_path: Path, picks: list[tuple[tuple[int, int], int]]):
    """يفتح شاشة القص على أول صورة، والباقي طابور كما يبنيه قص المجموعة."""
    library = library_with_four(tmp_path)
    groups = by_size(library)
    entries = [groups[size][index] for size, index in picks]
    app = open_app(library)
    app.crop_queue = list(entries[1:])
    app.crop_total = len(entries)
    app.show_crop(entries[0], return_to_detail=False)
    return app, entries


def test_two_same_size_photos_keep_one_x_at_one_x(tmp_path: Path) -> None:
    app, entries = start_queue(tmp_path, [(BIG, 0), (BIG, 1)])
    assert pixels(entries[0]) == pixels(entries[1]), "التجهيزة ليست بالحجم نفسه"
    assert app._zoom == 1.0

    app._advance_crop_queue()

    assert app.current is entries[1], "لم ينتقل إلى الصورة التالية"
    assert app._zoom == 1.0
    assert app._offset == [0.0, 0.0]


def test_two_same_size_photos_keep_four_x_at_four_x(tmp_path: Path) -> None:
    app, entries = start_queue(tmp_path, [(BIG, 0), (BIG, 1)])
    assert pixels(entries[0]) == pixels(entries[1]), "التجهيزة ليست بالحجم نفسه"
    app._zoom_to(4.0, (0.5, 0.5))
    fit_before = app._fit_size
    pan_before = tuple(app._offset)

    app._advance_crop_queue()

    assert app.current is entries[1]
    assert app._fit_size == fit_before, "المقاس نفسه أعطى عرضاً مختلفاً، فلا تكبير يُورَّث"
    assert app._zoom == 4.0, "التكبير عاد إلى 1x على صورة بالحجم نفسه"
    # الموضع نفسه أيضاً: 4x بلا إزاحة يعني ركن الصورة، لا ما كان تحت اليد
    assert tuple(app._offset) == pytest.approx(pan_before, abs=2.0)
    # والصورة تغطي النافذة، فلا فراغ عند الحافة
    width, height = app._viewport
    image_width, image_height = app._image_screen_size()
    assert app._offset[0] <= 0 and app._offset[0] >= width - image_width - 1
    assert app._offset[1] <= 0 and app._offset[1] >= height - image_height - 1


def test_a_different_size_photo_resets_to_one_x(tmp_path: Path) -> None:
    app, entries = start_queue(tmp_path, [(BIG, 0), (SMALL, 0)])
    assert pixels(entries[0]) != pixels(entries[1]), "التجهيزة ليست بحجمين مختلفين"
    app._zoom_to(4.0, (0.5, 0.5))
    assert app._zoom == 4.0

    app._advance_crop_queue()

    assert app.current is entries[1]
    assert app._zoom == 1.0, "تكبير محفوظ من صورة أخرى الحجم"
    assert app._offset == [0.0, 0.0]
    assert app._image_screen_size() == (float(app._fit_size[0]), float(app._fit_size[1]))


def test_opening_a_photo_fresh_starts_at_one_x(tmp_path: Path) -> None:
    """الفتح من المكتبة ليس خطوة في طابور: لا تكبير يُورَّث بين صورتين متساويتين."""
    library = library_with_four(tmp_path)
    groups = by_size(library)
    first, second = groups[BIG][0], groups[BIG][1]
    assert pixels(first) == pixels(second), "التجهيزة ليست بالحجم نفسه"
    app = open_app(library)

    app.show_crop(first, return_to_detail=False)
    app._zoom_to(4.0, (0.5, 0.5))
    app.show_library()
    app.show_crop(second, return_to_detail=False)

    assert app._zoom == 1.0, "تكبير صورة سابقة وصل إلى فتح جديد"
    assert app._offset == [0.0, 0.0]
