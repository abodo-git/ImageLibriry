"""قاعدة: المقابض الثمانية تبقى قابلة للإمساك عند أي تكبير.

قيس في نافذة حقيقية: عند 4x كان الإطار والمقابض تُرسم خارج النافذة المقطوعة،
فلا يبقى ما يُمسك ولا ما يقول أين التحديد. الرسم يُقيَّد بالنافذة، والصندوق
المحفوظ لا يُقيَّد: هو ما اختاره المستخدم وما سيُحفظ.

الاختبار مِلكة لا مظهراً: كل مقبض يُمسك في مكانه المرسوم، وسحبه يغيّر
الصندوق المحفوظ. اختبار «ثمانية مربعات موجودة» يمرّ وهي مكوّمة في زاوية.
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

EDGES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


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


def press(app, point: tuple[float, float]) -> None:
    app._crop_pan_start(
        SimpleNamespace(local_position=SimpleNamespace(x=point[0], y=point[1]))
    )


def move(app, point: tuple[float, float]) -> None:
    app._crop_pan_update(
        SimpleNamespace(local_position=SimpleNamespace(x=point[0], y=point[1]))
    )


@pytest.mark.parametrize("edge", EDGES)
def test_every_handle_is_grabbable_and_resizes_at_four_times(
    tmp_path: Path, edge: str
) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    point = app._handle_points[edge]
    width, height = app._viewport
    assert 0 <= point[0] <= width and 0 <= point[1] <= height, (
        f"المقبض {edge} خارج النافذة: {point}"
    )

    # والمقبض كله داخل النافذة: نصف مقبض مقطوع نصفه نصفُ هدف
    handle = app.handles[edge]
    assert handle.left >= 0 and handle.top >= 0
    assert handle.left + app.HANDLE <= width + 0.5
    assert handle.top + app.HANDLE <= height + 0.5

    box_before = app._box
    press(app, point)
    assert app._mode == "resize", f"المقبض {edge} لا يُمسك: {app._mode}"
    assert app._edge == edge, f"المقبض {edge} اختار حدّاً آخر: {app._edge}"

    # السحب إلى الداخل: الإطار هنا هو الصورة كلها، فلا مساحة للتوسيع
    dx = 20 if "w" in edge else -20
    dy = 20 if "n" in edge else -20
    move(app, (point[0] + dx, point[1] + dy))
    assert app._box != box_before, f"سحب المقبض {edge} لم يغيّر الصندوق المحفوظ"
    app._crop_pan_end(None)


def test_the_drawn_frame_stays_inside_the_viewport_at_four_times(
    tmp_path: Path,
) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    width, height = app._viewport
    assert app.crop_rect.left >= 0 and app.crop_rect.top >= 0
    assert app.crop_rect.left + app.crop_rect.width <= width + 0.5
    assert app.crop_rect.top + app.crop_rect.height <= height + 0.5
    # والصندوق المحفوظ لم يتغيّر: التقييد للرسم وحده
    assert app._box == (0.0, 0.0, 1.0, 1.0)


def test_a_handle_whose_edge_continues_beyond_says_so(tmp_path: Path) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    assert app.handles["w"].tooltip == "الحدّ يمتد خارج ما تراه"
    app._zoom_to(1.0, (0.5, 0.5))
    assert app.handles["w"].tooltip is None


def _dash_segments(gradient) -> list[tuple[float, str]]:
    """مقاطع الحدّ (الطول، اللون) كأجزاء من طوله، بعد دمج المتجاور المتساوي."""
    stops = list(gradient.stops)
    colours = list(gradient.colors)
    merged: list[tuple[float, str]] = []
    for index in range(len(stops) - 1):
        length = stops[index + 1] - stops[index]
        if length <= 0:
            continue
        colour = colours[index]
        if merged and merged[-1][1] == colour:
            merged[-1] = (merged[-1][0] + length, colour)
        else:
            merged.append((length, colour))
    return merged


def test_an_edge_that_continues_beyond_is_dashed_and_the_others_stay_solid(
    tmp_path: Path,
) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    for side, bar in app.edge_bars.items():
        assert bar.gradient is not None, f"الحدّ {side} مصمت وهو خارج النافذة"
        assert bar.bgcolor is None

    app._zoom_to(1.0, (0.5, 0.5))
    for side, bar in app.edge_bars.items():
        assert bar.gradient is None, f"الحدّ {side} متقطّع وهو داخل النافذة"
        assert bar.bgcolor == "#F59E0B"


def test_the_dashes_are_equal_and_read_the_same_at_any_zoom(tmp_path: Path) -> None:
    app = crop_screen(tmp_path)
    app._zoom_to(4.0, (0.5, 0.5))
    segments = _dash_segments(app.edge_bars["n"].gradient)
    assert segments, "لا شرط في الحدّ"
    length = app._viewport[0]
    visible = [seg for seg in segments if seg[1] != ft.Colors.TRANSPARENT]
    gaps = [seg for seg in segments if seg[1] == ft.Colors.TRANSPARENT]
    assert visible and gaps, segments
    # 6 بكسل ظاهر و6 فاصل، بغضّ النظر عن طول الحدّ
    assert all(abs(seg[0] * length - 6) <= 0.51 for seg in visible), visible
    assert all(abs(seg[0] * length - 6) <= 0.51 for seg in gaps[:-1]), gaps
    stops = list(app.edge_bars["n"].gradient.stops)
    assert stops == sorted(stops) and stops[0] == 0.0 and stops[-1] == 1.0
