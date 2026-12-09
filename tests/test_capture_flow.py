"""الالتقاط بنافذة tk: كل طريق ينتهي بعودة البرنامج وبجملة، والصورة بعده بلا تعتيم.

ونافذة اللون: تعرض الصورة الملتقطة والقائمة معاً، والشريط يعيد البحث على
الصورة نفسها بلا التقاط جديد، والضغط على صورة يفتحها في المكتبة.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from test_rotate_batch import FakePage

import capture
import selector
from core import Library
from ui import capture_flow
from ui.capture_flow import CaptureFlow


@pytest.fixture
def library(tmp_path: Path) -> Library:
    (tmp_path / "Data").mkdir()
    gradient().save(tmp_path / "Data" / "p1.jpg", quality=95)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(50):
        pass
    lib.fill_missing_colours()
    yield lib
    lib.close()


@pytest.fixture(autouse=True)
def _no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_flow, "HIDE_SETTLE_SECONDS", 0)
    monkeypatch.setattr(capture_flow, "GONE_SETTLE_SECONDS", 0)


def make_flow(library, **kwargs) -> tuple[CaptureFlow, FakePage, list]:
    page = FakePage()
    page.window = SimpleNamespace(visible=True)
    toasts: list[tuple[str, bool]] = []
    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    flow = CaptureFlow(
        page,
        library,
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


def gradient(width: int = 400, height: int = 300) -> Image.Image:
    """تدرّج هادئ: بصمته اللونية تصمد أمام التصغير، بخلاف نسيج عشوائي."""
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for x in range(width):
        draw.line(
            [(x, 0), (x, height)],
            fill=(40 + x * 200 // width, 120, 200 - x * 150 // width),
        )
    return image


def test_the_window_comes_back_after_a_successful_selection(library) -> None:
    flow, page, _ = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert flow._closed


def test_the_window_comes_back_when_the_selection_raises(library) -> None:
    """استثناء في خيط tk: البرنامج لا يبقى مخفياً، والجملة تصل."""

    def broken():
        raise RuntimeError("tk failed")

    flow, page, toasts = make_flow(library, select=broken)
    run(flow)
    assert page.window.visible is True
    assert toasts and toasts[0][1] is True
    assert "tk failed" not in toasts[0][0], "نص الاستثناء وصل إلى الشاشة"


def test_the_window_comes_back_when_the_grab_raises(library) -> None:
    def broken(_rect):
        raise OSError("screen")

    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=broken
    )
    run(flow)
    assert page.window.visible is True
    assert toasts


def test_cancelling_restores_without_a_complaint(library) -> None:
    flow, page, toasts = make_flow(library, select=lambda: None)
    run(flow)
    assert page.window.visible is True
    assert toasts == []


def test_the_window_is_hidden_during_the_selection(library) -> None:
    seen: list[bool] = []
    holder: dict = {}

    def select():
        seen.append(holder["page"].window.visible)
        return None

    flow, page, _ = make_flow(library, select=select)
    holder["page"] = page
    run(flow)
    assert seen == [False], "النافذة كانت ظاهرة أثناء الاختيار"


def test_the_shot_is_taken_after_the_selector_returns(library) -> None:
    order: list[str] = []

    def select():
        order.append("select")
        return (100, 100, 400, 300)

    def grab(_rect):
        order.append("grab")
        return NOISY

    flow, _page, _ = make_flow(library, select=select, region_grabber=grab)
    run(flow)
    assert order == ["select", "grab"]


def texts(control) -> list[str]:
    """كل نص ظاهر تحت عنصر: الشجرة كافية للحكم على ما يراه المستخدم."""
    found: list[str] = []
    value = getattr(control, "value", None)
    if isinstance(value, str):
        found.append(value)
    for attribute in ("controls", "content", "actions", "title"):
        child = getattr(control, attribute, None)
        if isinstance(child, list):
            for item in child:
                found.extend(texts(item))
        elif child is not None and not isinstance(child, str):
            found.extend(texts(child))
    return found


def test_the_window_shows_the_crop_and_the_list_at_once(library) -> None:
    """النافذة تُفتح بالصورة الملتقطة والقائمة معاً: لا شريط تقدّم ولا انتظار."""
    shot = gradient().resize((300, 200))
    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: shot
    )
    run(flow)
    assert page.dialogs, "النافذة لم تُعرض"
    assert flow.view is not None
    assert Path(flow.view.crop.src).exists(), "الصورة الملتقطة غير معروضة"
    said = texts(flow.view.body)
    assert any("أقرب الصور لوناً" in line for line in said), said
    assert flow.view.items, "صورة المكتبة نفسها لم تظهر"
    assert toasts == []


def test_a_chip_opens_the_photo_in_the_library(library) -> None:
    """الضغط على صورة في القائمة يفتحها في المكتبة ويغلق النافذة."""
    shot = gradient().resize((300, 200))
    picked: list[str] = []
    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: shot
    )
    flow.on_pick = picked.append
    run(flow)
    assert flow.view is not None
    chip = flow.view.items[0]
    flow.view._pick(chip.rel_path)
    assert picked == [chip.rel_path]
    assert page.window.visible is True
    assert toasts == []


def test_no_match_says_so_in_the_window(library) -> None:
    """لا مطابقة: الصورة الملتقطة ظاهرة والجملة تقول إن المنطقة لم تُوجد."""
    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert flow.view is not None
    assert flow.view.message == capture.CaptureError.MESSAGES["no_match"]
    assert Path(flow.view.crop.src).exists(), "الصورة الملتقطة غير معروضة"
    assert toasts == []


def test_a_flat_region_is_searched_like_any_other_colour(library) -> None:
    """اللون الواحد لم يبق سبباً للرفض: كان رفضاً للبصمة، واللون هو السؤال."""
    white = Image.new("RGB", (300, 200), (255, 255, 255))
    calls: list[int] = []

    def grab(_rect):
        calls.append(1)
        return white

    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=grab
    )
    run(flow)
    assert calls == [1]
    assert page.window.visible is True
    assert flow.view is not None
    assert flow.view.message != capture.CaptureError.MESSAGES["flat"]
    assert toasts == []


def test_the_slider_researches_without_a_new_grab(library) -> None:
    """تغيير الحدّ يعيد البحث على الصورة الملتقطة نفسها: لا تصوير ثانٍ."""
    shot = gradient().resize((300, 200))
    calls: list[int] = []

    def grab(rect):
        calls.append(1)
        return shot

    flow, _page, _toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=grab
    )
    run(flow)
    assert calls == [1]
    assert flow.view is not None
    flow.view._threshold_changed(2.0)
    assert flow.threshold == 2.0
    assert flow.view.threshold == 2.0
    assert calls == [1], "الشريط صوّر الشاشة مرة أخرى"
    flow.view._threshold_changed(40.0)
    assert flow.view.threshold == 40.0
    assert calls == [1]


def test_a_failed_search_still_restores(library, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("search blew up")

    monkeypatch.setattr(capture, "capture_colour", broken)
    flow, page, toasts = make_flow(
        library, select=lambda: (100, 100, 400, 300), region_grabber=lambda _r: NOISY
    )
    run(flow)
    assert page.window.visible is True
    assert toasts


def test_the_ui_loop_refusing_a_callback_still_restores(library) -> None:
    """حلقة الواجهة ترفض: العودة تُنفَّذ مباشرة بدل أن تبقى النافذة مخفية."""
    page = FakePage()
    page.window = SimpleNamespace(visible=True)

    def refuse(_callback):
        raise RuntimeError("loop closed")

    layout = capture.Layout([capture.Monitor(0, 0, 1200, 850)])
    flow = CaptureFlow(
        page,
        library,
        on_pick=lambda _rel: None,
        on_ui=refuse,
        toast=lambda *_: None,
        layout_provider=lambda: layout,
        select=lambda: None,
    )
    run(flow)
    assert page.window.visible is True


def test_the_log_gets_a_closing_line_on_every_path(library, tmp_path) -> None:
    import recorder

    log = recorder.Recorder(tmp_path / "capture.log")
    flow, _page, _ = make_flow(library, select=lambda: None, recorder=log)
    run(flow)
    text = (tmp_path / "capture.log").read_text(encoding="utf-8")
    assert "capture_closed" in text
    assert "log: written" in text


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
