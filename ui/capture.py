"""طبقة الالتقاط: نافذة شفافة على سطح المكتب الحقيقي، ومستطيل يُسحب عليها، ثم المطابقات.

الصورة تُجمّد أولاً ثم يُسحب فوقها، لا العكس: لو صوّرنا بعد السحب لكان
مستطيل السحب نفسه داخل الصورة. والمؤشر يُقرأ من النظام لا من أحداث الواجهة،
فالسحب يعمل حتى حين لا تُسلَّم الأحداث إلى النافذة.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import flet as ft

import capture
import tiles
import version
from core import result_count
from ui.theme import ACCENT, BORDER, CARD, MUTED, TEXT

POLL_SECONDS = 0.03
# الشريط يختفي وحده: لا يجلس فوق الشيء الذي ينظر إليه المستخدم.
HINT_SECONDS = 2.5
# الإخفاء يصل إلى المركّب في الرسم التالي، وتصويرٌ قبل ذلك يُصوّر النافذة ظاهرة.
HIDE_SETTLE_SECONDS = 0.6
# أطول انتظار لوصول أمر الإخفاء إلى خيط الواجهة قبل التصوير.
HIDE_CONFIRM_SECONDS = 2.0
# إن لم يظهر بعد الإفلات شيء ولم تُغلق الطبقة خلال هذه المدة، تُغلق وحدها.
WATCHDOG_SECONDS = 15.0
# أشفّ لون لا يمرّ منه الفأر إلى ما تحته: ألفا 1 من 255 لا يُرى، لكنه ليس صفراً.
CAPTURE_CLEAR = "#01000000"
UNIFORM_SPREAD = 1.0
PREPARING = "أجهّز الشاشة…"
UNIFORM_FAILURE = (
    "الصورة المأخوذة لون واحد، فلم أبحث بها. "
    "قد تكون الطبقة لم تغب عن الشاشة. جرّب مرة أخرى."
)
WATCHDOG_NOTE = "لم يكتمل البحث في وقته، فأُغلق الالتقاط. جرّب مرة أخرى."
HINT = "اسحب مستطيلاً حول الصورة. أصغر ما يُبحث به ربع الصورة، والبرنامج يقصّ إلى أقرب مقاس."
# علامة المنطقة المطابقة، بلون مختلف عن مستطيل السحب
MATCH_MARK = "#2563EB"


def share_text(share: float) -> str:
    """نسبة الصورة التي طابقت، بكلمات لا بكسر."""
    percent = max(1, min(100, round(share * 100)))
    if percent >= 100:
        return "الصورة كاملة"
    return f"{percent}%"


class CaptureOverlay:
    """طبقة تغطي النافذة: صورة الشاشة، والسحب، والمطابقات."""

    def __init__(
        self,
        page,
        index: tiles.TileIndex,
        *,
        on_pick: Callable[[str], None] | None = None,
        desktop_provider: Callable[[], tuple[Any, capture.Layout]] | None = None,
        pointer_reader: Callable[[], tuple[int, int, bool] | None] | None = None,
        indexing: Callable[[], bool] | None = None,
        on_ui: Callable[[Callable[[], None]], None] | None = None,
        interval: float = POLL_SECONDS,
        cancel_reader: Callable[[], bool] | None = None,
        region_grabber: Callable[[capture.Rect], Any] | None = None,
        recorder: Any = None,
        dpi_mode: str = "",
        opened_at: float | None = None,
    ) -> None:
        self.page = page
        self.index = index
        self.on_pick = on_pick
        self.on_close: Callable[[], None] | None = None
        self.desktop_provider = desktop_provider or self._grab_desktop
        self.pointer_reader = pointer_reader or capture.read_pointer
        # الزر الأيمن يُلغي كما في البرنامج الذي يستخدمه: يده تعرفه من هناك.
        self.cancel_reader = cancel_reader or capture.right_button_down
        # المنطقة تُصوَّر من الشاشة وقت الإفلات، بعد خروج الطبقة من الشاشة.
        self.region_grabber = region_grabber or capture.grab
        # السجل اختياري: غيابه لا يغيّر أي سلوك، ووجوده يكتب ما حدث بالأرقام.
        self.recorder = recorder
        self.dpi_mode = dpi_mode
        self.opened_at = opened_at
        self._drag_started: float | None = None
        self._drag_ended: float | None = None
        self.close_note = ""
        self._watchdog: Any = None
        self.indexing = indexing or (lambda: False)
        # كل ما يلمس الشاشة يمر من خيط الواجهة: تحديث من خيط القراءة لا يصل
        # إلى الشاشة أصلاً (قيس: الشريط والنتائج بقيا مخفيين).
        self.on_ui = on_ui or (lambda callback: callback())
        self.interval = interval
        self.desktop: Any = None
        self.layout: capture.Layout | None = None
        self.mapper: capture.WindowMapper | None = None
        self.tracker = capture.DragTracker()
        self._was_bg: Any = None
        self._was_page_bg: Any = None
        self.selection = ft.Container(
            left=0,
            top=0,
            width=0,
            height=0,
            visible=False,
            border=ft.Border.all(2, ACCENT),
            bgcolor="#33FFFFFF",
            border_radius=4,
        )
        # علامتان لا علامة واحدة: المستطيل الذي سحبه المستخدم يبقى كما رسمه،
        # والمنطقة التي طابقت تُرسم بجانبه بلون آخر. مستطيل واحد يتبدّل بين
        # المعنيين يجعل الجملة والرسم يتحدثان عن شيئين في صورة واحدة.
        self.match = ft.Container(
            left=0,
            top=0,
            width=0,
            height=0,
            visible=False,
            border=ft.Border.all(3, MATCH_MARK),
            border_radius=4,
        )
        self.status = ft.Text(HINT, size=12, color=TEXT)
        self.results = ft.Row([], spacing=10, wrap=True)
        # الطبقة تُموضَع بأطراف صريحة: حاوية بلا ارتفاع تُرسم بارتفاع صفر،
        # فكانت شريط النتائج موجوداً في الشجرة ولا يظهر على الشاشة.
        # مسار السجل يُعرض ليُنسخ ويُرسل: ملف لا يعرف أحد مكانه لا يُرسل.
        self.log_line = ft.Text("", size=10, color=MUTED, selectable=True)
        self.results_box = ft.Container(
            content=ft.Column(
                [
                    self.results,
                    ft.Row(
                        [
                            self.log_line,
                            ft.TextButton("إغلاق", on_click=lambda _event: self.cancel()),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                ],
                spacing=6,
                tight=True,
            ),
            visible=False,
            padding=10,
            bgcolor=CARD,
            border_radius=12,
            left=16,
            right=16,
            bottom=16,
        )
        # الشريط يُبنى أولاً ليُخفى وحده بعد ثوانٍ: البطاقة ضرورية لقراءة
        # النص فوق خلفية لا نعرف لونها، وهي أول ما يختفي حتى لا تحجب شيئاً.
        self.hint_bar = ft.Container(
            content=ft.Row(
                [
                    ft.Text("التقاط", size=16, weight=ft.FontWeight.BOLD, color=TEXT),
                    ft.Text(f"v{version.VERSION}", size=11, color=MUTED),
                    self.status,
                    ft.Container(expand=True),
                    ft.TextButton("إلغاء", on_click=lambda _event: self.cancel()),
                ],
                spacing=12,
            ),
            left=16,
            right=16,
            top=12,
            padding=10,
            bgcolor=CARD,
            border_radius=12,
        )
        self.root = ft.Stack(
            [
                self.selection,
                self.match,
                self.hint_bar,
                self.results_box,
            ],
            expand=True,
        )
        self._stop = threading.Event()
        self._hint_timer: threading.Timer | None = None
        self._grab_thread: threading.Thread | None = None
        self._thread: threading.Thread | None = None
        self._cancelled = False
        self._was_on_key: Any = None
        self._ui_loop: Any = None

    # ---- دورة الحياة ---------------------------------------------------
    def _grab_desktop(self) -> tuple[Any, capture.Layout]:
        """مقاس الشاشة فقط: لا تصوير قبل السحب، والصورة تُؤخذ عند الإفلات."""
        return None, capture.monitors()

    def _log(self, method: str, *args: Any, **kwargs: Any) -> None:
        """كل كتابة سجل محاطة: فشل السجل لا يصل إلى المستخدم ولا يوقف الالتقاط."""
        if self.recorder is None:
            return
        with contextlib.suppress(Exception):
            getattr(self.recorder, method)(*args, **kwargs)

    def _transparent(self, window, on: bool) -> None:
        """نافذة شفافة تماماً: سطح المكتب يظهر كما هو، ولا تعتيم ولا لون."""
        with contextlib.suppress(Exception):
            if on:
                self._was_bg = getattr(window, "bgcolor", None)
                self._was_page_bg = getattr(self.page, "bgcolor", None)
                if window is not None:
                    window.bgcolor = CAPTURE_CLEAR
                self.page.bgcolor = CAPTURE_CLEAR
            else:
                if window is not None:
                    window.bgcolor = self._was_bg
                self.page.bgcolor = self._was_page_bg

    def _hide_window(self, window) -> bool:
        """يخفي نافذة البرنامج مؤقتاً، ويقول هل أخفاها فعلاً.

        الإخفاء لا التصغير: إخفاء النافذة يزيلها عن الشاشة مباشرة، بينما
        التصغير يحتاج مدير نوافذ يرسوها في الشريط، وقد لا يحدث قبل التصوير.
        """
        if window is None:
            return False
        with contextlib.suppress(Exception):
            window.visible = False
            self.page.update()
            return True
        return False

    def _show_window(self, window, hidden: bool) -> None:
        """يعيد النافذة بعد التصوير، حتى لو فشل التصوير."""
        if not hidden or window is None:
            return
        with contextlib.suppress(Exception):
            window.visible = True
            self.page.update()

    def start(self, autostart: bool = True) -> ft.Control:
        """يخفي البرنامج، ويصوّر ما وراءه، ثم يعرض الطبقة.

        الحجب هو الخطر: نافذة تُخفى ثم يُنتظر على خيط الواجهة لا تختفي أصلاً،
        لأن التحديث لا يصل إلى الشاشة حتى تعود الحلقة. فالإخفاء فوري، والانتظار
        والتصوير في خيط آخر، والعودة إلى الواجهة عبر on_ui.
        """
        window = getattr(self.page, "window", None)
        self._was_visible = bool(getattr(window, "visible", True))
        self._was_full_screen = bool(getattr(window, "full_screen", False))
        self._cancelled = False
        # الطبقة تغطي الشاشة، فهي التي تملك مفتاح الخروج: من لا يجد طريقاً
        # للخروج محبوس، وAlt+F4 ليس طريقاً يليق بأداة.
        self._was_on_key = getattr(self.page, "on_keyboard_event", None)
        with contextlib.suppress(Exception):
            self.page.on_keyboard_event = self._on_key
        self.status.value = PREPARING
        # الحلقة تُلتقط هنا لأننا على خيط الواجهة الآن. خيط التصوير يعود إليها،
        # ولا يعتمد على وجود loop على الصفحة: غيابه كان ينفّذ الرسم على خيط
        # التصوير، فلا يصل شيء إلى الشاشة.
        with contextlib.suppress(RuntimeError):
            self._ui_loop = asyncio.get_running_loop()
        if not autostart:
            # الاختبارات: الشاشة مزروعة والتصوير فوري، فلا نافذة تُخفى ولا انتظار.
            self._ready(window, autostart=False)
            return self.root
        self._hide_window(window)
        self._worker = threading.Thread(target=self._grab_then_ready, args=(window,), daemon=True)
        self._worker.start()
        return self.root

    def _grab_then_ready(self, window) -> None:
        """خيط التصوير: ينتظر اختفاء النافذة فعلاً، ثم يُكمل على خيط الواجهة."""
        time.sleep(HIDE_SETTLE_SECONDS)
        if self._ui_loop is not None:
            self._ui_loop.call_soon_threadsafe(lambda: self._ready(window))
        else:
            self._ready(window)

    def _ready(self, window, autostart: bool = True) -> None:
        """تصوير الشاشة ثم بناء الطبقة، على خيط الواجهة."""
        if self._cancelled:
            return
        try:
            self.desktop, self.layout = self.desktop_provider()
            # لا صورة مجمّدة: الطبقة نافذة على سطح المكتب لا صورة أمامه.
            self.desktop = None
        except capture.CaptureError as error:
            self.status.value = error.message
            self.status.color = "#B91C1C"
            self._show_window(window, True)
            with contextlib.suppress(Exception):
                self.page.update()
            return
        self._transparent(window, True)
        self._show_window(window, True)
        # الطبقة تملأ الشاشة كاملة، فتساوي صورة الشاشة بكسل ببكسل ولا يحتاج
        # تحويل المؤشر إلى تخمين. إن رفض النظام ملء الشاشة يبقى مقاس النافذة.
        # المقاس من الشاشة لا من الصورة: صورة ناقصة أو رمادية لا تصغّر السطح
        # الذي يسحب عليه المستخدم.
        if self.layout is not None:
            _left, _top, width, height = self.layout.union()
        else:
            width, height = 1200, 850
        # التكبير: النافذة تُقاس بوحدات منطقية، وصورة الشاشة ببكسلات فعلية.
        # الطبقة تُثبَّت على المقاس المنطقي، والتحويل يقسم على المعامل، فيقع
        # المستطيل تحت المؤشر على أي تكبير لشاشة واحدة.
        scale = 1.0
        if self.layout is not None and len(self.layout.monitors) == 1:
            scale = float(getattr(self.layout.monitors[0], "scale", 1.0) or 1.0)
        logical_width = width / scale
        logical_height = height / scale
        self._was_full_screen = bool(getattr(window, "full_screen", False))
        with contextlib.suppress(Exception):
            self._was_geometry = (
                getattr(window, "left", None),
                getattr(window, "top", None),
                getattr(window, "width", None),
                getattr(window, "height", None),
            )
        with contextlib.suppress(Exception):
            if window is not None:
                window.full_screen = True
                self.page.update()
        # المقاس يُفرض صراحةً بعد ملء الشاشة، ولا يُستبدل بمقاس النافذة أبداً:
        # ويندوز لم يُطبّق full_screen عنده، فبقي الإطار بمقاس نافذة البرنامج
        # (1200x824 عند تكبير 125%، أي 1500x1030 من شاشة 1920x1080). المقاس
        # من الشاشة، والنافذة تُضبط عليه، لا العكس.
        with contextlib.suppress(Exception):
            if window is not None:
                window.left = 0
                window.top = 0
                window.width = logical_width
                window.height = logical_height
                self.page.update()
        self.window_bounds = (
            getattr(window, "left", None),
            getattr(window, "top", None),
            getattr(window, "width", None),
            getattr(window, "height", None),
        )
        self.root.width = logical_width
        self.root.height = logical_height
        self.mapper = capture.WindowMapper(
            logical_width, logical_height, width, height
        )
        reason = capture.unsupported_reason(self.layout) if self.layout is not None else None
        if reason is not None:
            # الرفض قبل السحب لا بعده: مستطيل في غير موضعه أسوأ من رسالة صريحة.
            self.status.value = reason
            self.status.color = "#B91C1C"
            return
        monitors = self.layout.monitors if self.layout is not None else []
        self._log("environment", dpi_mode=self.dpi_mode, monitors=monitors)
        full_screen = bool(getattr(window, "full_screen", False))
        self._log(
            "step",
            "overlay_open",
            ok=True,
            detail=(
                f"union={width}x{height} scale={scale} "
                f"root={logical_width}x{logical_height} "
                f"window={self.window_bounds} fullscreen={full_screen} "
                f"page_bg={getattr(self.page, 'bgcolor', None)}"
            ),
        )
        if self.recorder is not None:
            self.log_line.value = f"السجل: {getattr(self.recorder, 'path', '')}"
        if self.opened_at is not None:
            self._log("gap", "press_to_overlay", time.monotonic() - self.opened_at)
        self.status.value = HINT
        self.page.update()
        if autostart:
            self._start_hint_timer()
        self._stop.clear()
        if autostart:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return


    def _start_hint_timer(self) -> None:
        """يُخفي الشريط بعد ثوانٍ، ويُلغى إن بدأ السحب أو أُلغي الالتقاط."""
        self._hint_timer = threading.Timer(HINT_SECONDS, self._hide_hint)
        self._hint_timer.daemon = True
        self._hint_timer.start()

    def _hide_hint(self) -> None:
        if self._cancelled:
            return
        loop = self._ui_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._hint_off)
        else:
            self._hint_off()

    def _hint_off(self) -> None:
        if self._cancelled or not self.hint_bar.visible:
            return
        self.hint_bar.visible = False
        with contextlib.suppress(Exception):
            self.page.update()

    def _start_watchdog(self) -> None:
        """شبكة أمان: إن لم تظهر نتيجة ولم تُغلق الطبقة، تُغلق وحدها."""
        self._watchdog = threading.Timer(WATCHDOG_SECONDS, self._watchdog_fired)
        self._watchdog.daemon = True
        self._watchdog.start()

    def _stop_watchdog(self) -> None:
        timer = getattr(self, "_watchdog", None)
        if timer is not None:
            timer.cancel()
            self._watchdog = None

    def _watchdog_fired(self) -> None:
        if self._cancelled or self._stop.is_set():
            return
        self.on_ui(
            lambda: self._end_with(WATCHDOG_NOTE, "watchdog")
        )

    def _stop_hint_timer(self) -> None:
        if self._hint_timer is not None:
            self._hint_timer.cancel()
            self._hint_timer = None

    def _on_key(self, event) -> None:
        """Esc يُلغي الالتقاط من أي لحظة، حتى وسط السحب."""
        key = str(getattr(event, "key", "") or "")
        if key in {"Escape", "Esc"} or key.endswith("Escape"):
            self.cancel()

    def cancel(self) -> None:
        """خروج بلا التقاط: الشاشة تعود كما كانت، ولا شيء يبقى فوقها."""
        self._cancelled = True
        self._stop_hint_timer()
        self.stop()

    def stop(self) -> None:
        self._stop.set()
        self._stop_hint_timer()
        self._stop_watchdog()
        window = getattr(self.page, "window", None)
        with contextlib.suppress(Exception):
            if window is not None:
                window.full_screen = bool(getattr(self, "_was_full_screen", False))
                window.visible = bool(getattr(self, "_was_visible", True))
                # الهندسة تُعاد كما كانت: الإطار غيّر مقاس النافذة وموضعها.
                saved = getattr(self, "_was_geometry", None)
                if saved is not None:
                    names = ("left", "top", "width", "height")
                    for name, value in zip(names, saved, strict=False):
                        if value is not None:
                            setattr(window, name, value)
            self.page.update()
        with contextlib.suppress(Exception):
            self.page.on_keyboard_event = self._was_on_key
        self._transparent(window, False)
        if self.on_close is not None:
            self.on_close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self.interval)

    # ---- السحب ---------------------------------------------------------
    def tick(self) -> None:
        """قراءة واحدة للمؤشر: تحرّك المستطيل، وعند الإفلات تبحث."""
        if self._cancelled or self.mapper is None:
            return
        if self.cancel_reader():
            # الزر الأيمن: إلغاء فقط، ولا شيء آخر يحدث بالنافذة أو بالبرنامج.
            # يبقى حيّاً بعد الإفلات أيضاً: مخرج لا يعمل إلا قبل السحب يترك من
            # أنهى سحبه بلا مخرج. وعلى خيط الواجهة لأن النافذة تُلمس منه.
            self.on_ui(self.cancel)
            return
        if self.tracker.finished:
            return
        reading = self.pointer_reader()
        if reading is None:
            return
        x, y, pressed = reading
        window_x, window_y = self.mapper.to_window(x, y)
        rect = self.tracker.feed(round(window_x), round(window_y), pressed)
        if self.tracker.start is not None and self._drag_started is None:
            self._drag_started = time.monotonic()
            self._log(
                "event",
                "drag_start",
                pointer=f"{x},{y}",
                computed=f"{window_x:.1f},{window_y:.1f}",
            )
        if rect is not None:
            self._stop_hint_timer()
            self._hide_hint()
            self.paint(rect)
        if self.tracker.finished and rect is not None:
            self._drag_ended = time.monotonic()
            self._log(
                "event",
                "drag_end",
                rect=f"{rect.left},{rect.top},{rect.width},{rect.height}",
            )
            self.search(rect)

    def paint(self, rect: capture.Rect) -> None:
        # سحب جديد يمحو علامة المطابقة السابقة: هي تخصّ سحباً انتهى.
        self.match.visible = False
        self.selection.left = rect.left
        self.selection.top = rect.top
        self.selection.width = rect.width
        self.selection.height = rect.height
        self.selection.visible = rect.width > 0 and rect.height > 0
        self._update()

    def search(self, window_rect: capture.Rect) -> None:
        """يُخفي الطبقة أولاً، ثم يصوّر المستطيل من الشاشة كما هي، ثم يبحث.

        الترتيب هو الضمان: ما يراه المستخدم جزء من النافذة، فتصويرٌ قبل
        الإخفاء يضع ما رسمته الطبقة داخل الصورة المبحوث عنها.
        """
        if self.mapper is None or self.layout is None:
            return
        left, top = self.mapper.to_desktop(window_rect.left, window_rect.top)
        right, bottom = self.mapper.to_desktop(window_rect.right, window_rect.bottom)
        rect = capture.Rect.from_points(left, top, right, bottom)
        self.status.value = "أصوّر المنطقة…"
        self.status.color = TEXT
        self._update()
        window = getattr(self.page, "window", None)
        # الإخفاء على خيط الواجهة لا على خيط القراءة: تحديث من خيط خلفي لا يصل
        # إلى الشاشة، فكانت النافذة تبقى ظاهرة والتصوير يلتقطها بيضاء. والتصوير
        # لا يبدأ قبل أن يؤكد خيط الواجهة أنه نفّذ الإخفاء.
        hidden = threading.Event()

        def hide() -> None:
            try:
                with contextlib.suppress(Exception):
                    if window is not None:
                        window.visible = False
                    self.page.update()
                self._log(
                    "event",
                    "hide_done",
                    visible=getattr(window, "visible", None),
                )
            finally:
                hidden.set()

        self.on_ui(hide)
        self._stop_watchdog()
        self._start_watchdog()
        self._grab_thread = threading.Thread(
            target=self._grab_region, args=(window, rect, hidden), daemon=True
        )
        self._grab_thread.start()

    @staticmethod
    def _is_uniform(shot: Any) -> bool:
        """صورة بلون واحد: ما ظهر فيها سطح المكتب، أو لم يبقَ فيها شيء."""
        try:
            from PIL import ImageStat

            stat = ImageStat.Stat(shot.convert("RGB"))
            return bool(sum(stat.stddev) / 3 < UNIFORM_SPREAD)
        except Exception:  # noqa: BLE001 - لا نحكم بما لم نستطع قياسه
            return False

    def _grab_region(
        self, window, rect: capture.Rect, hidden: threading.Event | None = None
    ) -> None:
        """خيط التصوير: ينتظر خروج الطبقة من الشاشة فعلاً، ثم يصوّر المنطقة."""
        if hidden is not None and not hidden.wait(HIDE_CONFIRM_SECONDS):
            self._log("event", "hide_not_confirmed", seconds=HIDE_CONFIRM_SECONDS)
        time.sleep(HIDE_SETTLE_SECONDS)
        started = time.monotonic()
        shot = None
        failure = ""
        for attempt in (1, 2):
            try:
                shot = self.region_grabber(rect)
                failure = ""
            except capture.CaptureError as error:
                shot, failure = None, error.message
            except Exception as error:  # noqa: BLE001 - كل فشل نظام سبب واحد
                shot, failure = None, str(error)
            if shot is None or not self._is_uniform(shot):
                break
            if attempt == 1:
                # لون واحد: غالباً لم تغب الطبقة بعد. مهلة أطول ومحاولة أخيرة.
                self._log("event", "grab_uniform_retry", attempt=attempt)
                time.sleep(HIDE_SETTLE_SECONDS)
        if shot is not None and self._is_uniform(shot):
            shot, failure = None, UNIFORM_FAILURE
        self._log(
            "step",
            "grab",
            ok=shot is not None,
            seconds=time.monotonic() - started,
            detail=self._describe_shot(rect, shot, failure),
        )
        if self._ui_loop is not None:
            self._ui_loop.call_soon_threadsafe(
                lambda: self._after_grab(window, rect, shot, failure)
            )
        else:
            self._after_grab(window, rect, shot, failure)

    @staticmethod
    def _describe_shot(rect: capture.Rect, shot: Any, failure: str) -> str:
        """ما أعاده التصوير بالأرقام: المقاس، والتوحّد، ومتوسط وانتشار عيّنة."""
        if shot is None:
            return f"rect={rect.left},{rect.top},{rect.width},{rect.height} error={failure}"
        try:
            from PIL import ImageStat

            stat = ImageStat.Stat(shot.convert("RGB"))
            mean = sum(stat.mean) / 3
            spread = sum(stat.stddev) / 3
            return (
                f"rect={rect.left},{rect.top},{rect.width},{rect.height} "
                f"size={shot.size[0]}x{shot.size[1]} "
                f"mean={mean:.1f} spread={spread:.1f} "
                f"uniform={spread < 1.0}"
            )
        except Exception:  # noqa: BLE001 - وصف فاشل لا يمنع الكتابة
            return f"rect={rect.left},{rect.top},{rect.width},{rect.height} size=? "

    def _after_grab(self, window, rect: capture.Rect, shot, failure: str) -> None:
        """على خيط الواجهة: تُعاد النافذة، ثم يُبحث في الصورة المأخوذة."""
        try:
            self._finish_grab(window, rect, shot, failure)
        except Exception:  # noqa: BLE001 - الطبقة تبقى صالحة للاستخدام
            # استثناء هنا لا يُغلق البرنامج: جملة في الشريط، والسحب يبقى.
            # نص الاستثناء لا يصل إلى المستخدم: يذهب إلى السجل لا إلى الشاشة.
            self._end_with("تعذّر إكمال البحث. جرّب السحب مرة أخرى.", "search_exception")

    def _finish_grab(self, window, rect: capture.Rect, shot, failure: str) -> None:
        if window is not None:
            with contextlib.suppress(Exception):
                window.visible = True
                self.page.update()
        if self._cancelled:
            return
        if shot is None:
            self._end_with(
                failure or capture.CaptureError.MESSAGES["grab_failed"], "grab_failed"
            )
            return

        def grabber(chosen: capture.Rect):
            dx = chosen.left - rect.left
            dy = chosen.top - rect.top
            return shot.crop((dx, dy, dx + chosen.width, dy + chosen.height))

        layout = self.layout
        if layout is None:
            return
        outcome = capture.capture_and_search(
            layout, rect, self.index, grabber=grabber, indexing=self.indexing()
        )
        self._log(
            "step",
            "search",
            count=len(outcome.matches),
            ok=outcome.state == "found",
            detail=f"state={outcome.state}",
        )
        if self._drag_ended is not None:
            self._log("gap", "drag_end_to_result", time.monotonic() - self._drag_ended)
        self.show(outcome)

    def _end_with(self, note: str, reason: str) -> None:
        """نهاية بلا نتيجة: الطبقة تُغلق دائماً، والبرنامج يعود، والجملة تصل.

        كانت الطبقة تبقى بعد أي فشل بلا مخرج، فتبقى الشاشة «مجمّدة» حتى
        يُقتل البرنامج. الآن كل مسار لا نتيجة فيه ينتهي هنا.
        """
        self.close_note = note
        self._log("event", "closing", reason=reason, note=note)
        self.stop()

    # ---- العرض ---------------------------------------------------------
    def show(self, outcome: capture.Outcome) -> None:
        if self._cancelled:
            # بحثٌ وصل بعد الإلغاء لا يرسم على طبقة أُغلقت.
            return
        self._last_outcome = outcome
        if outcome.state != "found":
            self._end_with(outcome.message, f"state_{outcome.state}")
            return
        self._stop_watchdog()
        share = outcome.level or 1.0
        count = len(outcome.matches)
        # «الصورة كاملة من الصورة» ليست جملة: الكمال لا يحتاج نسبةً إلى نفسه.
        of_photo = "" if share >= 0.999 else " من الصورة"
        self.status.value = f"طابق {share_text(share)}{of_photo}، و{result_count(count)}."
        self.status.color = TEXT
        if outcome.rect is not None and self.mapper is not None:
            marked = self.mapper.window_rect(outcome.rect)
            self.match.left = marked.left
            self.match.top = marked.top
            self.match.width = marked.width
            self.match.height = marked.height
            self.match.visible = marked.width > 0 and marked.height > 0
        self.results.controls = [self._result_tile(match) for match in outcome.matches[:12]]
        self.results_box.visible = True
        self._update()

    def _result_tile(self, match: tiles.RegionMatch) -> ft.Control:
        library = getattr(self.index, "library", None)
        source = ""
        if library is not None:
            path = library.thumbnail_path_for(match.rel_path)
            source = str(path) if path.exists() else ""
        return ft.Container(
            width=132,
            padding=6,
            bgcolor=CARD,
            border=ft.Border.all(1, BORDER),
            border_radius=10,
            on_click=lambda _event, rel=match.rel_path: self._pick(rel),
            content=ft.Column(
                [
                    ft.Image(
                        src=source,
                        width=120,
                        height=90,
                        fit=ft.BoxFit.COVER,
                        border_radius=6,
                        error_content=ft.Text("بلا مصغرة", size=10),
                    ),
                    ft.Text(Path(match.rel_path).name, size=10, color=TEXT, max_lines=1),
                    ft.Text(f"{match.percent}% · {match.correlation:.2f}", size=9, color=MUTED),
                ],
                spacing=3,
                tight=True,
            ),
        )

    def _pick(self, rel_path: str) -> None:
        if self.on_pick is not None:
            self.on_pick(rel_path)
        self.stop()

    def _update(self) -> None:
        """الرسم على خيط الواجهة، لا على خيط القراءة."""
        self.on_ui(self._paint)

    def _paint(self) -> None:
        # تحديث الصفحة كلها لا كل عنصر على حدة: تحديث عنصر تابع كان يمرّ مرة
        # ثم لا يصل بعدها شيء إلى الشاشة، فبقي المستطيل على أول مقاس رُسم.
        with contextlib.suppress(Exception):
            self.page.update()
        with contextlib.suppress(Exception):
            self.results_box.update()
        with contextlib.suppress(Exception):
            self.page.update()
