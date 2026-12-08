"""الالتقاط بنافذة tk: كل طريق ينتهي بعودة البرنامج وبجملة، والصورة بعده بلا تعتيم."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from test_rotate_batch import FakePage
from test_tiles import patterned

import capture
import selector
import tiles
from core import Library
from ui import capture_flow
from ui.capture_flow import CaptureFlow, share_text


@pytest.fixture
def library(tmp_path: Path) -> Library:
    (tmp_path / "Data").mkdir()
    image = patterned(1)
    image.save(tmp_path / "Data" / "p1.jpg", quality=90)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(50):
        pass
    yield lib
    lib.close()


@pytest.fixture
def index(library: Library) -> tiles.TileIndex:
    built = tiles.TileIndex(library)
    built.index_all()
    return built


@pytest.fixture(autouse=True)
def _no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_flow, "HIDE_SETTLE_SECONDS", 0)
    monkeypatch.setattr(capture_flow, "GONE_SETTLE_SECONDS", 0)


def make_flow(index, **kwargs) -> tuple[CaptureFlow, FakePage, list]:
    page = FakePage()
    page.window = SimpleNamespace(visible=True)
    toasts: list[tuple[str, bool]] = []
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    flow = CaptureFlow(
        page,
        index,
        on_pick=lambda _rel: None,
        on_ui=lambda callback: callback(),
        toast=lambda message, error: toasts.append((message, error)),
        layout_provider=lambda: layout,
        **kwargs,
    )
    return flow, page, toasts


def run(flow: CaptureFlow) -> None:
    flow.start()
    if flow.thread is not None:
        flow.thread.join(10)


NOISY = Image.effect_noise((300, 200), 60).convert("RGB")


def test_the_window_comes_back_after_a_successful_selection(index) -> None:
    flow, page, _ = make_flow(
        index, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert flow._closed


def test_the_window_comes_back_when_the_selection_raises(index) -> None:
    """استثناء في خيط tk: البرنامج لا يبقى مخفياً، والجملة تصل."""

    def broken():
        raise RuntimeError("tk failed")

    flow, page, toasts = make_flow(index, select=broken)
    run(flow)
    assert page.window.visible is True
    assert toasts and toasts[0][1] is True
    assert "tk failed" not in toasts[0][0], "نص الاستثناء وصل إلى الشاشة"


def test_the_window_comes_back_when_the_grab_raises(index) -> None:
    def broken(_rect):
        raise OSError("screen")

    flow, page, toasts = make_flow(
        index, select=lambda: (100, 100, 400, 300), region_grabber=broken
    )
    run(flow)
    assert page.window.visible is True
    assert toasts


def test_cancelling_restores_without_a_complaint(index) -> None:
    flow, page, toasts = make_flow(index, select=lambda: None)
    run(flow)
    assert page.window.visible is True
    assert toasts == []


def test_the_window_is_hidden_during_the_selection(index) -> None:
    seen: list[bool] = []
    holder: dict = {}

    def select():
        seen.append(holder["page"].window.visible)
        return None

    flow, page, _ = make_flow(index, select=select)
    holder["page"] = page
    run(flow)
    assert seen == [False], "النافذة كانت ظاهرة أثناء الاختيار"


def test_the_shot_is_taken_after_the_selector_returns(index) -> None:
    order: list[str] = []

    def select():
        order.append("select")
        return (100, 100, 400, 300)

    def grab(_rect):
        order.append("grab")
        return NOISY

    flow, _page, _ = make_flow(index, select=select, region_grabber=grab)
    run(flow)
    assert order == ["select", "grab"]


def test_a_blank_region_is_one_grab_and_a_sentence(index) -> None:
    white = Image.new("RGB", (300, 200), (255, 255, 255))
    calls: list[int] = []

    def grab(_rect):
        calls.append(1)
        return white

    flow, page, toasts = make_flow(
        index, select=lambda: (100, 100, 400, 300), region_grabber=grab
    )
    run(flow)
    assert calls == [1]
    assert page.window.visible is True
    assert toasts[0][0] == capture.CaptureError.MESSAGES["flat"]


def test_no_match_is_a_sentence_and_the_window_is_back(index) -> None:
    flow, page, toasts = make_flow(
        index, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert toasts and toasts[0][0]


def test_an_exception_in_the_search_still_restores(index, monkeypatch) -> None:
    monkeypatch.setattr(capture, "capture_and_search", lambda *a, **k: 1 / 0)
    flow, page, toasts = make_flow(
        index, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert toasts


def test_the_ui_loop_refusing_a_callback_still_restores(index) -> None:
    """حلقة الواجهة ترفض: العودة تُنفَّذ مباشرة بدل أن تبقى النافذة مخفية."""
    page = FakePage()
    page.window = SimpleNamespace(visible=True)

    def refuse(_callback):
        raise RuntimeError("loop closed")

    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    flow = CaptureFlow(
        page,
        index,
        on_pick=lambda _rel: None,
        on_ui=refuse,
        toast=lambda *_: None,
        layout_provider=lambda: layout,
        select=lambda: None,
    )
    run(flow)
    assert page.window.visible is True


def test_indexing_refuses_before_anything_is_hidden(index) -> None:
    flow, page, toasts = make_flow(index, select=lambda: (1, 1, 99, 99), indexing=lambda: True)
    run(flow)
    assert page.window.visible is True
    assert toasts[0][0] == capture.CaptureError("indexing").message


def test_the_log_gets_a_closing_line_on_every_path(index, tmp_path) -> None:
    import recorder

    log = recorder.Recorder(tmp_path / "capture.log")
    flow, _page, _ = make_flow(index, select=lambda: None, recorder=log)
    run(flow)
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert "capture_closed" in text
    assert "log: written" in text


@pytest.mark.parametrize(("share", "text"), [(1.0, "الصورة كاملة"), (0.5, "50%"), (0.25, "25%")])
def test_the_share_is_written_in_words(share: float, text: str) -> None:
    assert share_text(share) == text


# ---- المحدِّد: كما في برنامجه -------------------------------------------------
def test_normalise_orders_the_corners_and_rejects_a_speck() -> None:
    assert selector.normalise((300, 200), (100, 50)) == (100, 50, 300, 200)
    assert selector.normalise((10, 10), (12, 12)) is None


def test_the_alpha_is_one_constant_above_zero() -> None:
    assert 0 < selector.ALPHA <= 1


# ---- المحدِّد بـ tk حقيقي تحت شاشة افتراضية ---------------------------------
def test_a_real_selection_window_returns_the_dragged_box_and_leaves_no_window(
    tmp_path: Path,
) -> None:
    if not (shutil.which("xvfb-run") and shutil.which("xdotool")):
        pytest.skip("يحتاج xvfb-run وxdotool")
    try:
        import tkinter  # noqa: F401
    except ImportError:
        pytest.skip("لا tkinter")
    script = tmp_path / "drive.py"
    script.write_text(
        "import subprocess, sys, threading, time\n"
        f"sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})\n"
        "import selector\n"
        "def drag():\n"
        "    time.sleep(1.5)\n"
        "    for cmd in (['mousemove','300','200'],['mousedown','1'],['mousemove','400','300'],"
        "['mousemove','500','400'],['mouseup','1']):\n"
        "        subprocess.run(['xdotool']+cmd); time.sleep(0.3)\n"
        "threading.Thread(target=drag, daemon=True).start()\n"
        "print('BOX', selector.select_region(give_up_ms=15000))\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        ["xvfb-run", "-a", "-s", "-screen 0 1200x850x24", sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ},
    )
    assert "BOX (300, 200, 500, 400)" in done.stdout, done.stdout + done.stderr


def test_the_selector_gives_up_and_returns_none_by_itself(tmp_path: Path) -> None:
    if not (shutil.which("xvfb-run")):
        pytest.skip("يحتاج xvfb-run")
    script = tmp_path / "idle.py"
    script.write_text(
        f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})\n"
        "import selector\nprint('BOX', selector.select_region(give_up_ms=800))\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        ["xvfb-run", "-a", sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "BOX None" in done.stdout, done.stdout + done.stderr


_ = threading


def test_the_packaged_tk_check_reports_loaded(tmp_path: Path) -> None:
    import tk_check

    report = tmp_path / "tk.txt"
    code = tk_check.run(["x", "--check-tk", str(report)])
    assert code == 0
    assert report.read_text(encoding="utf-8").splitlines()[-1] == "result: loaded"


def test_the_shot_after_the_selector_holds_no_dim(tmp_path: Path) -> None:
    """التصوير بعد إغلاق نافذة tk: بكسل المنطقة كما كان، بلا تعتيم من النافذة."""
    if not (shutil.which("xvfb-run") and shutil.which("xdotool")):
        pytest.skip("يحتاج xvfb-run وxdotool")
    try:
        import tkinter  # noqa: F401
    except ImportError:
        pytest.skip("لا tkinter")
    script = tmp_path / "after.py"
    script.write_text(
        "import os, subprocess, sys, threading, time, tkinter\n"
        f"sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})\n"
        "import capture, selector\n"
        "desk = tkinter.Tk()\n"
        "desk.overrideredirect(True)\n"
        "desk.geometry('1200x850+0+0')\n"
        "desk.configure(bg='#c81e1e')\n"
        "desk.update()\n"
        "time.sleep(0.4)\n"
        "def drag():\n"
        "    time.sleep(1.5)\n"
        "    for cmd in (['mousemove','300','200'],['mousedown','1'],['mousemove','400','300'],"
        "['mousemove','500','400'],['mouseup','1']):\n"
        "        subprocess.run(['xdotool']+cmd); time.sleep(0.3)\n"
        "threading.Thread(target=drag, daemon=True).start()\n"
        "box = selector.select_region(give_up_ms=15000)\n"
        "print('BOX', box)\n"
        "time.sleep(0.4)\n"
        "inside = capture.grab(capture.Rect(300, 200, 200, 200)).convert('RGB')\n"
        "outside = capture.grab(capture.Rect(0, 0, 100, 100)).convert('RGB')\n"
        "print('INSIDE', inside.getpixel((100, 100)), inside.getpixel((1, 1)))\n"
        "print('OUTSIDE', outside.getpixel((50, 50)))\n"
        "sys.stdout.flush()\n"
        "os._exit(0)\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        ["xvfb-run", "-a", "-s", "-screen 0 1200x850x24", sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    out = done.stdout + done.stderr
    assert "BOX (300, 200, 500, 400)" in done.stdout, out
    assert "INSIDE (200, 30, 30) (200, 30, 30)" in done.stdout, out
    assert "OUTSIDE (200, 30, 30)" in done.stdout, out
