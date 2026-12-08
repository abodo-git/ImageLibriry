"""التقاط منطقة من الشاشة والبحث عنها في المكتبة.

كل إحداثي في هذا الملف **بكسل فعلي**: ما يعطيه النظام عن الشاشات والمؤشر،
لا ما يعطيه إطار الواجهة. السبب أن فليت يعمل بوحدات منطقية تتغيّر بتكبير
الشاشة، والشاشة الثانية قد تكون بتكبير مختلف، وأصل الشاشة العلوية أو اليسرى
قد يكون سالباً. البكسل الفعلي هو الفضاء الوحيد الذي تصحّ فيه هذه الحالات
كلها معاً، والمؤشر يُقرأ من النظام لا من أحداث الواجهة، فالسحب يعمل حتى حين
لا تُسلَّم أحداث الفأرة إلى النافذة.
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from PIL import Image

import tiles

# أصغر منطقة تُبحث: أصغر من ذلك لا تحمل تفصيلاً يكفي للتمييز.
MIN_REGION = 24


class Monitor(NamedTuple):
    """شاشة واحدة بإحداثيات فعلية ونسبة تكبيرها (1.0 = 100%)."""

    x: int
    y: int
    width: int
    height: int
    scale: float = 1.0
    primary: bool = False
    # المساحة المتاحة داخل الشاشة بلا شريط المهام، حين يعطيها النظام
    work: tuple[int, int, int, int] | None = None

    @property
    def work_area(self) -> tuple[int, int, int, int]:
        """المساحة المتاحة، أو حدود الشاشة إن لم يعطها النظام."""
        if self.work is not None:
            return self.work
        return (self.x, self.y, self.width, self.height)


def unsupported_reason(layout: Layout) -> str | None:
    """لماذا لا يُرسم مستطيل دقيق على هذه الشاشة، أو None إن كانت مدعومة.

    الطبقة نافذة واحدة على شاشة واحدة، وصورة الشاشات كلها تُضغط داخلها. حين
    تكون الشاشات أكثر من واحدة يقع المستطيل في غير موضعه؛ والقول بذلك أصدق من
    رسم مستطيل خاطئ والتزام الصمت. أما تكبير شاشة واحدة فيُحسب: معامل واحد
    يُطبَّق في الاتجاهين.
    """
    monitors = getattr(layout, "monitors", [])
    if len(monitors) > 1:
        return "هذه النسخة تدعم شاشة واحدة: مع أكثر من شاشة يقع المستطيل في غير موضعه."
    # شاشة واحدة بأي تكبير مدعومة: النافذة تغطيها كلها، فالمعامل واحد معروف
    # ويُطبَّق في الاتجاهين. الرفض يبقى لما لا يُحسب: أكثر من شاشة، وتكبيرات
    # مختلفة بينها.
    return None


class Layout:
    """ترتيب الشاشات كما يعطيه النظام، وكل الحسابات عليه."""

    def __init__(self, monitors: list[Monitor]) -> None:
        if not monitors:
            raise ValueError("لا شاشة معروفة")
        self.monitors = list(monitors)

    def union(self) -> tuple[int, int, int, int]:
        """المستطيل الذي يغطي الشاشات كلها، وقد يكون أصله سالباً."""
        left = min(monitor.x for monitor in self.monitors)
        top = min(monitor.y for monitor in self.monitors)
        right = max(monitor.x + monitor.width for monitor in self.monitors)
        bottom = max(monitor.y + monitor.height for monitor in self.monitors)
        return (left, top, right - left, bottom - top)

    def monitor_at(self, x: int, y: int) -> Monitor | None:
        for monitor in self.monitors:
            if (
                monitor.x <= x < monitor.x + monitor.width
                and monitor.y <= y < monitor.y + monitor.height
            ):
                return monitor
        return None

    def scale_at(self, x: int, y: int) -> float:
        monitor = self.monitor_at(x, y)
        return monitor.scale if monitor else 1.0

    def logical_size(self, rect: Rect) -> tuple[float, float]:
        """مقاس المنطقة كما تراه العين على شاشتها، بعد التكبير."""
        scale = self.scale_at(rect.center[0], rect.center[1]) or 1.0
        return (rect.width / scale, rect.height / scale)

    def clamp(self, rect: Rect) -> Rect:
        left, top, width, height = self.union()
        x1 = max(left, min(left + width, rect.left))
        y1 = max(top, min(top + height, rect.top))
        x2 = max(left, min(left + width, rect.right))
        y2 = max(top, min(top + height, rect.bottom))
        return Rect.from_points(x1, y1, x2, y2)


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @classmethod
    def from_points(cls, x1: int, y1: int, x2: int, y2: int) -> Rect:
        return cls(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)


class CaptureError(Exception):
    """سبب عدم إمكان الالتقاط، ورسالته كما تُعرض للمستخدم."""

    MESSAGES = {
        "too_small": "المنطقة صغيرة جداً. اسحب مستطيلاً أكبر.",
        "off_screen": "المنطقة خارج الشاشات المعروفة.",
        "flat": "المنطقة لون واحد، فلا شيء فيها يُقارن.",
        "grab_failed": "تعذّر تصوير الشاشة. جرّب مرة أخرى.",
        "indexing": "فهرس البحث قيد البناء. انتظر انتهاءه ثم أعد المحاولة.",
        "no_match": "لم أجد هذه المنطقة في المكتبة.",
        "stopped": "أوقفت البحث قبل أن ينتهي.",
        "restore_failed": "تعذّر إرجاع نافذة البرنامج. أغلقها وافتحها من جديد.",
    }

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(self.MESSAGES.get(reason, reason) + (f" ({detail})" if detail else ""))

    @property
    def message(self) -> str:
        return str(self)


class _MonitorRect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _MonitorRect),
        ("rcWork", _MonitorRect),
        ("dwFlags", ctypes.c_ulong),
    ]


def _monitors_windows() -> list[Monitor] | None:
    try:
        loader = getattr(ctypes, "WinDLL", None)
        if loader is None:
            return None
        user32 = loader("user32")
        found: list[Monitor] = []

        def callback(handle, _dc, _rect, _data):
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(_MonitorInfo)
            if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                return 1
            rect = info.rcMonitor
            scale = 1.0
            try:
                shcore = loader("shcore")
                dpi_x = ctypes.c_uint()
                dpi_y = ctypes.c_uint()
                if (
                    shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
                    == 0
                ):
                    scale = max(1.0, dpi_x.value / 96.0)
            except Exception:
                scale = 1.0
            work = info.rcWork
            found.append(
                Monitor(
                    int(rect.left),
                    int(rect.top),
                    int(rect.right - rect.left),
                    int(rect.bottom - rect.top),
                    scale,
                    bool(info.dwFlags & 1),
                    (
                        int(work.left),
                        int(work.top),
                        int(work.right - work.left),
                        int(work.bottom - work.top),
                    ),
                )
            )
            return 1

        proc = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.POINTER(_MonitorRect),
            ctypes.c_double,
        )(callback)
        if not user32.EnumDisplayMonitors(None, None, proc, 0):
            return None
        return found or None
    except Exception:
        return None


def _monitors_x11() -> list[Monitor] | None:
    opened = _x11()
    if opened is None:
        return None
    xlib, display = opened
    try:
        xlib.XDefaultScreen.restype = ctypes.c_int
        xlib.XDefaultScreen.argtypes = [ctypes.c_void_p]
        xlib.XDisplayWidth.restype = ctypes.c_int
        xlib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XDisplayHeight.restype = ctypes.c_int
        xlib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        screen = xlib.XDefaultScreen(display)
        width = int(xlib.XDisplayWidth(display, screen))
        height = int(xlib.XDisplayHeight(display, screen))
        return [Monitor(0, 0, width, height, 1.0, True)]
    except Exception:
        return None
    finally:
        xlib.XCloseDisplay(display)


def monitors() -> Layout:
    """الشاشات الفعلية بترتيبها الحقيقي، لا شاشة واحدة مفترضة.

    أي فشل في قراءة النظام يعود بشاشة واحدة بحجم النافذة، لأن الالتقاط
    بلا شاشة معروفة أسوأ من التقاط بشاشة واحدة.
    """
    if sys.platform.startswith("win"):
        found = _monitors_windows()
        if found:
            return Layout(found)
    else:
        found = _monitors_x11()
        if found:
            return Layout(found)
    return Layout([Monitor(0, 0, 1280, 720, 1.0, True)])


def snap_candidates(rect: Rect) -> list[tuple[float, Rect]]:
    """المنطقة نفسها عند كل مقاس بلاطة، مقتطعة من وسطها.

    السحب اليدوي لا يطابق حدّ بلاطة أبداً، فأقرب مقاس هو ما يُبحث به فعلاً،
    والواجهة ترسم المستطيل المقتطع ليرى المستخدم ما طابقه لا ما رسمه.
    """
    found: list[tuple[float, Rect]] = []
    for fraction in tiles.LEVELS:
        width = max(1, round(rect.width * fraction))
        height = max(1, round(rect.height * fraction))
        left = rect.left + (rect.width - width) // 2
        top = rect.top + (rect.height - height) // 2
        found.append((fraction, Rect(left, top, width, height)))
    return found


class WindowRect(NamedTuple):
    """مستطيل بوحدات النافذة: كسور، لأن القسمة على المعامل لا تعطي أعداداً صحيحة."""

    left: float
    top: float
    width: float
    height: float


class WindowMapper:
    """نافذة تعرض صورة الشاشة كلها بمقاس آخر، والتحويل بينهما.

    صورة الشاشة تُعرض ممدودة على النافذة، فالسحب يُقرأ ببكسل الشاشة ثم
    يُرسم بإحداثي النافذة، والعكس عند البحث.
    """

    def __init__(
        self, window_width: float, window_height: float, desktop_width: int, desktop_height: int
    ) -> None:
        self.window_width = max(1.0, float(window_width))
        self.window_height = max(1.0, float(window_height))
        self.desktop_width = max(1, int(desktop_width))
        self.desktop_height = max(1, int(desktop_height))

    def to_window(self, x: float, y: float) -> tuple[float, float]:
        return (
            x * self.window_width / self.desktop_width,
            y * self.window_height / self.desktop_height,
        )

    def to_desktop(self, x: float, y: float) -> tuple[int, int]:
        return (
            round(x * self.desktop_width / self.window_width),
            round(y * self.desktop_height / self.window_height),
        )

    def window_rect(self, rect: Rect) -> WindowRect:
        # بلا تقريب إلى وحدات كاملة: تقريبٌ بوحدة منطقية يعني خطأً يساوي المعامل
        # بكسلاً على الشاشة، وهو ما يُقاس هنا.
        left, top = self.to_window(rect.left, rect.top)
        right, bottom = self.to_window(rect.right, rect.bottom)
        return WindowRect(left, top, right - left, bottom - top)


def _grab_pillow(rect: Rect) -> Image.Image:
    from PIL import ImageGrab

    return ImageGrab.grab(bbox=rect.box, all_screens=True)


def grab(rect: Rect, grabber: Callable[[Rect], Image.Image] | None = None) -> Image.Image:
    """تصوير المنطقة بالبكسل الفعلي. أي فشل من النظام يصبح سبباً مفهوماً."""
    try:
        shot = (grabber or _grab_pillow)(rect)
    except CaptureError:
        raise
    except Exception as error:  # noqa: BLE001 - أي فشل من النظام سبب واحد للمستخدم
        raise CaptureError("grab_failed", str(error)) from error
    if shot is None:
        raise CaptureError("grab_failed")
    width, height = shot.size
    if abs(width - rect.width) > 2 or abs(height - rect.height) > 2:
        raise CaptureError(
            "grab_failed", f"النظام أعاد {width}x{height} بدل {rect.width}x{rect.height}"
        )
    return shot


def check_region(image: Image.Image, rect: Rect | None = None) -> None:
    """يرفض ما لا يمكن البحث فيه، قبل أي مسح للفهرس."""
    if rect is not None and (rect.width < MIN_REGION or rect.height < MIN_REGION):
        raise CaptureError("too_small", f"{rect.width}x{rect.height}")
    if image.size[0] < MIN_REGION or image.size[1] < MIN_REGION:
        raise CaptureError("too_small", f"{image.size[0]}x{image.size[1]}")
    if tiles.region_is_flat(image):
        raise CaptureError("flat")


class DragTracker:
    """يتبع السحب من قراءات المؤشر: نقطة البداية حيث ضُغط الزر.

    لا يعتمد على أحداث الواجهة، لأنها قد لا تُسلَّم للنافذة أصلاً.
    """

    def __init__(self) -> None:
        self.start: tuple[int, int] | None = None
        self.current: tuple[int, int] | None = None
        self.finished = False

    def feed(self, x: int, y: int, pressed: bool) -> Rect | None:
        if pressed and self.start is None:
            self.start = (x, y)
            self.current = (x, y)
            return None
        # موضع الإفلات هو الزاوية الأخيرة: بلا تحديثه يبقى المستطيل عند
        # آخر قراءة مضغوطة، فيصغر عن المنطقة التي رسمها المستخدم.
        self.current = (x, y)
        if not pressed and self.start is not None:
            self.finished = True
        return self.rect

    @property
    def rect(self) -> Rect | None:
        if self.start is None or self.current is None:
            return None
        return Rect.from_points(*self.start, *self.current)


class _WinPoint(ctypes.Structure):
    """POINT: لا نستورد ctypes.wintypes كي يبقى الملف قابلاً للفحص على لينكس."""

    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _read_pointer_windows() -> tuple[int, int, bool] | None:
    try:
        loader = getattr(ctypes, "WinDLL", None)
        if loader is None:
            return None
        user32 = loader("user32")
        point = _WinPoint()
        if not user32.GetCursorPos(ctypes.byref(point)):
            return None
        pressed = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        return (int(point.x), int(point.y), pressed)
    except Exception:
        return None


def _x11() -> tuple[Any, int] | None:
    """مكتبة X11 مع تعريف أنواع صريح.

    بلا ``argtypes`` يمرّر ctypes المؤشر كعدد 32 بت، فيُقتطع عنوان 64 بت
    ويسقط البرنامج بلا رسالة. هذا حدث فعلاً هنا قبل تعريف الأنواع.
    """
    try:
        xlib = ctypes.CDLL("libX11.so.6")
        xlib.XOpenDisplay.restype = ctypes.c_void_p
        xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        xlib.XDefaultRootWindow.restype = ctypes.c_ulong
        xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        display = xlib.XOpenDisplay(None)
        if not display:
            return None
        return xlib, display
    except Exception:
        return None


def _read_pointer_x11() -> tuple[int, int, bool] | None:
    opened = _x11()
    if opened is None:
        return None
    xlib, display = opened
    try:
        root = ctypes.c_ulong(xlib.XDefaultRootWindow(display))
        root_return = ctypes.c_ulong()
        child_return = ctypes.c_ulong()
        root_x = ctypes.c_int()
        root_y = ctypes.c_int()
        win_x = ctypes.c_int()
        win_y = ctypes.c_int()
        mask = ctypes.c_uint()
        xlib.XQueryPointer.restype = ctypes.c_int
        xlib.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        ok = xlib.XQueryPointer(
            display,
            root,
            ctypes.byref(root_return),
            ctypes.byref(child_return),
            ctypes.byref(root_x),
            ctypes.byref(root_y),
            ctypes.byref(win_x),
            ctypes.byref(win_y),
            ctypes.byref(mask),
        )
        if not ok:
            return None
        return (root_x.value, root_y.value, bool(mask.value & (1 << 8)))
    finally:
        xlib.XCloseDisplay(display)


AWARENESS_MODE = ""


def set_dpi_awareness() -> str:
    """يُعلم ويندوز أن البرنامج واعٍ بالدقة، قبل أول لمس للشاشة.

    النظام-واعي أولاً لأنه المسار المُثبَت على جهاز المستخدم (من برنامجه
    المرجعي)، ثم النداء القديم. الفشل لا يمنع التشغيل، ويعود نصٌّ يُكتب في
    السجل بدل أن يُفترض نجاحه.
    """
    global AWARENESS_MODE
    if not sys.platform.startswith("win"):
        AWARENESS_MODE = "not-windows"
        return AWARENESS_MODE
    try:
        loader = getattr(ctypes, "WinDLL", None)
        if loader is None:
            return "unavailable"
        with contextlib.suppress(Exception):
            if loader("shcore").SetProcessDpiAwareness(1) == 0:
                AWARENESS_MODE = "system-aware"
                return AWARENESS_MODE
        with contextlib.suppress(Exception):
            if loader("user32").SetProcessDPIAware():
                AWARENESS_MODE = "system-aware-legacy"
                return AWARENESS_MODE
        AWARENESS_MODE = "refused"
        return AWARENESS_MODE
    except Exception as error:  # noqa: BLE001 - أي فشل هنا يُكتب ولا يُخفي
        AWARENESS_MODE = f"failed: {error}"
        return AWARENESS_MODE


def right_button_down() -> bool:
    """الزر الأيمن مضغوط الآن؟ يُستخدم للإلغاء كما في برنامجه المرجعي."""
    if not sys.platform.startswith("win"):
        return False
    try:
        loader = getattr(ctypes, "WinDLL", None)
        if loader is None:
            return False
        return bool(loader("user32").GetAsyncKeyState(0x02) & 0x8000)
    except Exception:  # noqa: BLE001 - زر لا يُقرأ لا يُلغي
        return False


def read_pointer() -> tuple[int, int, bool] | None:
    """موضع المؤشر بالبكسل الفعلي، وهل الزر الأيسر مضغوط."""
    if sys.platform.startswith("win"):
        return _read_pointer_windows()
    return _read_pointer_x11()


class Outcome(NamedTuple):
    """نتيجة محاولة التقاط: الحالة، والمطابقات، والرسالة إن أخفقنا.

    rect هو ما بحث به البرنامج فعلاً: المنطقة بعد التقريب إلى أقرب مقاس
    بلاطة، لا المستطيل الذي رسمه المستخدم.
    """

    state: str
    rect: Rect | None
    matches: list[tiles.RegionMatch]
    message: str
    level: float | None = None
    stopped: bool = False


def capture_and_search(
    layout: Layout,
    rect: Rect,
    index: tiles.TileIndex,
    *,
    grabber: Callable[[Rect], Image.Image] | None = None,
    indexing: bool = False,
    limit: int = 24,
    verify_batch: int = tiles.VERIFY_BATCH,
    verify_originals: bool = False,
    budget_seconds: float = 0.0,
    progress: Callable[[str, int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    stats: dict[str, Any] | None = None,
) -> Outcome:
    """المسار كاملاً: التقاط، رفض ما لا يُبحث، بحث، نتيجة.

    الترتيب مقصود: الفهرس أولاً (فالبحث فيه بلا معنى وهو يُبنى)، ثم التصوير،
    ثم الرفض الرخيص، ثم المسح الغالي.
    """
    if indexing:
        return Outcome("indexing", rect, [], CaptureError("indexing").message)
    clamped = layout.clamp(rect)
    if clamped.width < MIN_REGION or clamped.height < MIN_REGION:
        return Outcome("too_small", clamped, [], CaptureError("too_small").message)
    try:
        image = grab(clamped, grabber)
        check_region(image, clamped)
    except CaptureError as error:
        return Outcome(error.reason, clamped, [], error.message)

    pieces: list[Image.Image] = []
    rects: list[Rect] = []
    for _fraction, sub in snap_candidates(clamped):
        if sub.width < MIN_REGION or sub.height < MIN_REGION:
            continue
        piece = image.crop(
            (
                sub.left - clamped.left,
                sub.top - clamped.top,
                sub.right - clamped.left,
                sub.bottom - clamped.top,
            )
        )
        if tiles.region_is_flat(piece):
            continue
        pieces.append(piece)
        rects.append(sub)
    if not pieces:
        return Outcome("flat", clamped, [], CaptureError("flat").message)

    deadline = time.monotonic() + budget_seconds if budget_seconds > 0 else None

    def stop_now() -> bool:
        """الإيقاف: طلب المستخدم أولاً، ثم انتهاء الوقت المحدّد.

        الوقت المحدّد يفوز على الدفعة: من كتب حدّاً زمنياً أراد ذلك الحدّ،
        فيُقال في النافذة إنه توقف بالوقت لا أن البحث انتهى.
        """
        if should_stop is not None and should_stop():
            if stats is not None:
                stats["stopped_by"] = "user"
            return True
        if deadline is not None and time.monotonic() >= deadline:
            if stats is not None:
                stats["stopped_by"] = "time"
            return True
        return False

    found = index.search_many(
        pieces,
        limit=limit,
        verify_batch=verify_batch,
        originals=verify_originals,
        progress=progress,
        should_stop=stop_now,
        stats=stats,
    )
    stopped = bool((stats or {}).get("stopped"))
    if not found:
        if stopped:
            return Outcome(
                "stopped", clamped, [], CaptureError("stopped").message, None, True
            )
        return Outcome("no_match", clamped, [], CaptureError("no_match").message)
    best = found[0]
    snapped = rects[best.query] if 0 <= best.query < len(rects) else clamped
    level = tiles.LEVELS[best.level] if 0 <= best.level < len(tiles.LEVELS) else None
    return Outcome("found", snapped, found, "", level, stopped)
