"""الالتقاط بنافذة tkinter: يخفي البرنامج، يختار المستخدم منطقة، ثم يبحث.

الترتيب: إخفاء نافذة Flet، نافذة tk تملك الفأر وتعيد المنطقة، تُغلق، تُصوَّر
المنطقة من الشاشة كما هي، يعود البرنامج، ثم يُبحث ويُعرض ما وُجد في حوار.
عودة نافذة Flet في ``finally`` على كل طريق: استثناء في خيط tk لا يترك
برنامجاً مخفياً.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import flet as ft

import capture
import selector
import tiles
from core import load_search_settings, save_search_settings
from ui.search_view import SearchView
from ui.theme import BORDER, CARD, MUTED, TEXT

HIDE_SETTLE_SECONDS = 0.6
# أقل مدة بين تحديثين لسطر التقدّم: الرقم يتغيّر مع كل دفعة، وإعادة الرسم مع
# كل صف تُثقل الواجهة بلا أن يقرأ المستخدم فرقاً.
PROGRESS_SECONDS = 0.2
# بعد إغلاق نافذة tk يحتاج DWM إطاراً ليزيلها قبل أن نصوّر.
GONE_SETTLE_SECONDS = 0.3


def share_text(share: float) -> str:
    """نسبة الصورة التي طابقت، بكلمات لا بكسر."""
    percent = max(1, min(100, round(share * 100)))
    if percent >= 100:
        return "الصورة كاملة"
    return f"{percent}%"


def describe_shot(rect: capture.Rect, shot: Any, failure: str) -> str:
    """ما أعاده التصوير بالأرقام: المقاس، والتوحّد، ومتوسط وانتشار عيّنة.

    اللون الواحد معلومة لا حكم: منطقة بيضاء فارغة التقاط صحيح.
    """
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


def result_tile(
    index: Any, match: tiles.RegionMatch, on_pick: Callable[[str], None]
) -> ft.Control:
    library = getattr(index, "library", None)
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
        on_click=lambda _event, rel=match.rel_path: on_pick(rel),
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


class CaptureFlow:
    def __init__(
        self,
        page: Any,
        index: Any,
        *,
        on_pick: Callable[[str], None],
        on_ui: Callable[[Callable[[], None]], None],
        toast: Callable[[str, bool], None],
        recorder: Any = None,
        indexing: Callable[[], bool] | None = None,
        select: Callable[[], selector.Box | None] | None = None,
        region_grabber: Callable[[capture.Rect], Any] | None = None,
        layout_provider: Callable[[], capture.Layout] | None = None,
        dpi_mode: str = "",
        opened_at: float | None = None,
    ) -> None:
        self.page = page
        self.index = index
        self.on_pick = on_pick
        self.on_ui = on_ui
        self.toast = toast
        self.recorder = recorder
        self.indexing = indexing or (lambda: False)
        self.select = select or selector.select_region
        self.region_grabber = region_grabber or capture.grab
        self.layout_provider = layout_provider or capture.monitors
        self.dpi_mode = dpi_mode
        self.opened_at = opened_at
        self.log_path = str(getattr(recorder, "path", "") or "")
        self.thread: threading.Thread | None = None
        self.view: SearchView | None = None
        self._cancel = threading.Event()
        self._stats: dict = {}
        # إعدادات البحث المتقدمة: تُقرأ مرة عند الفتح، وتُطبَّق على كل بحث
        self.settings = load_search_settings()
        self._crop_path = ""
        self._photos = 0
        self._last_progress = 0.0
        self._hidden = False
        self._restored = False
        self._closed = False
        self.note = ""

    # ---- السجل ---------------------------------------------------------
    def _log(self, method: str, *args: Any, **kwargs: Any) -> None:
        if self.recorder is None:
            return
        with contextlib.suppress(Exception):
            getattr(self.recorder, method)(*args, **kwargs)

    # ---- البدء (خيط الواجهة) -------------------------------------------
    def start(self) -> None:
        window = getattr(self.page, "window", None)
        # العدد يُقرأ على خيط الواجهة: اتصال SQLite لا يُستعمل من خيط آخر.
        self._photos = self._photo_count()
        try:
            if self.indexing():
                self._finish(capture.CaptureError("indexing").message, "indexing")
                return
            layout = self.layout_provider()
            reason = capture.unsupported_reason(layout)
            self._log("environment", dpi_mode=self.dpi_mode, monitors=layout.monitors)
            if reason is not None:
                self._finish(reason, "unsupported")
                return
            self._layout = layout
            with contextlib.suppress(Exception):
                if window is not None:
                    window.visible = False
                self.page.update()
            self._hidden = True
            if self.opened_at is not None:
                self._log("gap", "press_to_hidden", time.monotonic() - self.opened_at)
        except Exception as error:  # noqa: BLE001 - لا يخرج استثناء من هنا
            self._log("exception", "start", error)
            self._finish("تعذّر بدء الالتقاط.", "start_exception")
            return
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()

    # ---- العمل (خيط خلفي) ----------------------------------------------
    def _work(self) -> None:
        note, reason = "", "done"
        try:
            time.sleep(HIDE_SETTLE_SECONDS)
            opened = time.monotonic()
            box = self.select()
            self._log(
                "step",
                "select",
                seconds=time.monotonic() - opened,
                detail=f"box={box}",
            )
            if box is None:
                reason = "cancelled"
            else:
                note, reason = self._grab_and_search(box)
        except Exception as error:  # noqa: BLE001 - كل فشل هنا يُغلق ويُسجَّل
            self._log("exception", "work", error)
            note, reason = "تعذّر إكمال الالتقاط. جرّب مرة أخرى.", "work_exception"
        finally:
            self._on_ui(lambda: self._finish(note, reason))

    def _grab_and_search(self, box: selector.Box) -> tuple[str, str]:
        rect = capture.Rect.from_points(*box)
        time.sleep(GONE_SETTLE_SECONDS)
        started = time.monotonic()
        shot = None
        failure = ""
        try:
            shot = self.region_grabber(rect)
        except capture.CaptureError as error:
            failure = error.message
        except Exception as error:  # noqa: BLE001 - كل فشل نظام سبب واحد
            failure = str(error)
        self._log(
            "step",
            "grab",
            ok=shot is not None,
            seconds=time.monotonic() - started,
            detail=describe_shot(rect, shot, failure),
        )
        # البرنامج يعود قبل البحث: المستخدم يرى أن شيئاً يحدث.
        self._on_ui(self._restore)
        if shot is None:
            return failure or capture.CaptureError.MESSAGES["grab_failed"], "grab_failed"
        # النافذة تُفتح قبل البحث لا بعده: الصورة الملتقطة تُعرض، ويُقال ما يجري.
        self._crop_path = self._save_crop(shot)
        self._on_ui(self._open_view)

        def grabber(chosen: capture.Rect):
            dx, dy = chosen.left - rect.left, chosen.top - rect.top
            return shot.crop((dx, dy, dx + chosen.width, dy + chosen.height))

        searched = time.monotonic()
        try:
            outcome = capture.capture_and_search(
                self._layout,
                rect,
                self.index,
                grabber=grabber,
                indexing=self.indexing(),
                limit=self.settings.results,
                verify_batch=self.settings.batch,
                verify_originals=self.settings.originals,
                budget_seconds=float(self.settings.budget_seconds),
                progress=self._progress,
                should_stop=self._cancel.is_set,
                stats=self._stats,
            )
        except tiles.SearchCancelled:
            self._log(
                "step",
                "search",
                seconds=time.monotonic() - searched,
                count=0,
                ok=False,
                detail="state=cancelled",
            )
            self._log_search_split()
            self._on_ui(self._view_stopped)
            return "", "search_cancelled"
        self._log(
            "step",
            "search",
            seconds=time.monotonic() - searched,
            count=len(outcome.matches),
            ok=outcome.state == "found",
            detail=f"state={outcome.state}",
        )
        self._log_search_split()
        if outcome.state == "found":
            self._on_ui(lambda: self._view_found(outcome))
            return "", "found"
        if outcome.stopped:
            self._on_ui(lambda: self._view_stopped_early(outcome))
            return "", "state_stopped"
        self._on_ui(lambda: self._view_message(outcome.message))
        return "", f"state_{outcome.state}"

    # ---- النافذة (خيط الواجهة) -----------------------------------------
    def _save_crop(self, shot: Any) -> str:
        """المقصوص في ملف مؤقت يُعرض في النافذة، ويُحذف معها."""
        try:
            descriptor, name = tempfile.mkstemp(prefix="ImageLibrary-crop-", suffix=".png")
            os.close(descriptor)
            shot.convert("RGB").save(name, "PNG")
            return name
        except Exception as error:  # noqa: BLE001 - بلا صورة تعمل النافذة
            self._log("exception", "crop", error)
            return ""

    def _photo_count(self) -> int:
        photos = getattr(self.index, "photos", None)
        if photos is None:
            return 0
        try:
            return int(photos())
        except Exception:  # noqa: BLE001 - العدد معلومة إضافية لا شرط
            return 0

    def _open_view(self) -> None:
        self.view = SearchView(
            self.page,
            crop_path=self._crop_path,
            on_cancel=self._cancel.set,
            on_close=self._forget_crop,
            tile_builder=lambda match, pick: result_tile(self.index, match, pick),
            on_pick=self._pick_result,
            settings=self.settings,
            on_settings=self._save_settings,
            measure=self._measure_device,
        )
        self.view.open()

    def _save_settings(self, values: dict | None):
        """حفظ ما اختاره المستخدم، ثم إعادة قراءته كما سيُطبَّق فعلاً.

        ``None`` يعني «أعد القراءة فقط»: القياس يغيّر الأرقام التلقائية بلا
        أن يحفظ المستخدم شيئاً.
        """
        if values:
            with contextlib.suppress(Exception):
                save_search_settings(values)
        self.settings = load_search_settings()
        self._log(
            "step",
            "search_settings",
            count=self.settings.batch,
            detail=(
                f"batch={self.settings.batch} budget={self.settings.budget_seconds}"
                f" results={self.settings.results} originals={self.settings.originals}"
                f" batch_auto={self.settings.batch_auto}"
                f" budget_auto={self.settings.budget_auto}"
            ),
        )
        return self.settings

    def _measure_device(self, done: Callable[[dict], None]) -> None:
        """يقيس الجهاز على صور المستخدم في الخلف، ويسجّل ما قاسه بالأرقام."""

        def work() -> None:
            measured: dict = {}
            with contextlib.suppress(Exception):
                measured = tiles.measure_device(self.index)
            if measured:
                with contextlib.suppress(Exception):
                    save_search_settings({"search_measured": measured})
                self._log(
                    "step",
                    "device_measure",
                    count=int(measured.get("photos", 0)),
                    detail=(
                        f"thumb_ms={measured.get('thumb_ms', 0):.2f}"
                        f" original_ms={measured.get('original_ms', 0):.2f}"
                        f" rows_per_second={measured.get('rows_per_second', 0):.0f}"
                    ),
                )
                self.settings = load_search_settings()
            self._on_ui(lambda: done(measured))

        threading.Thread(target=work, daemon=True).start()

    def _pick_result(self, rel_path: str) -> None:
        with contextlib.suppress(Exception):
            self.on_pick(rel_path)

    def _forget_crop(self) -> None:
        if self._crop_path:
            with contextlib.suppress(OSError):
                Path(self._crop_path).unlink(missing_ok=True)
            self._crop_path = ""

    def _progress(self, phase: str, done: int, total: int) -> None:
        # المرحلتان تُخفَّفان بالوقت نفسه: التحقق يمرّ على آلاف الصور، فلا
        # يجوز أن يُحدَّث سطح المكتب عند كل واحدة.
        now = time.monotonic()
        if now - self._last_progress < PROGRESS_SECONDS and done < total:
            return
        self._last_progress = now
        self._on_ui(lambda: self._apply_progress(phase, done, total))

    def _apply_progress(self, phase: str, done: int, total: int) -> None:
        if self.view is not None:
            self.view.progress(phase, done, total)

    def _view_found(self, outcome: capture.Outcome) -> None:
        if self.view is not None:
            self.view.found(outcome, self._photos, self._stats)

    def _view_message(self, text: str) -> None:
        if self.view is not None:
            self.view.message(text, self._photos, self._stats)

    def _view_stopped(self) -> None:
        if self.view is not None:
            self.view.stopped()

    def _view_stopped_early(self, outcome: capture.Outcome) -> None:
        if self.view is not None:
            self.view.stopped_early(
                outcome, self._stats, by_time=self._stats.get("stopped_by") == "time"
            )

    def _log_search_split(self) -> None:
        """تفصيل البحث: المسح، والمرشحون، وثواني التحقق. هذا ما يفسّر الزمن."""
        if not self._stats:
            return
        self._log(
            "step",
            "search_scan",
            seconds=self._stats.get("scan_seconds", 0.0),
            count=int(self._stats.get("rows", 0)),
            detail=f"queries={self._stats.get('queries', 0)}",
        )
        self._log(
            "step",
            "search_verify",
            seconds=self._stats.get("verify_seconds", 0.0),
            count=int(self._stats.get("verified", 0)),
            detail=(
                f"photos={self._stats.get('photos', self._photos)}"
                f" candidates={int(self._stats.get('candidates', 0))}"
                f" checked={int(self._stats.get('checked', 0))}"
                f" done={int(self._stats.get('done', 0))}"
                f" skipped={int(self._stats.get('skipped', 0))}"
                f" stopped={bool(self._stats.get('stopped', False))}"
                f" batch={int(self._stats.get('batch', 0))}"
                f" thumbs={int(self._stats.get('thumb_opens', 0))}"
                f" originals={int(self._stats.get('original_opens', 0))}"
            ),
        )

    # ---- العودة (خيط الواجهة) ------------------------------------------
    def _on_ui(self, callback: Callable[[], None]) -> None:
        try:
            self.on_ui(callback)
        except Exception:  # noqa: BLE001 - لا نترك البرنامج مخفياً لأن الحلقة رفضت
            callback()

    def _restore(self) -> None:
        """يُعيد نافذة البرنامج. آمن أن يُنادى أكثر من مرة."""
        if self._restored:
            return
        self._restored = True
        window = getattr(self.page, "window", None)
        with contextlib.suppress(Exception):
            if window is not None and self._hidden:
                window.visible = True
            self.page.update()

    def _finish(self, note: str, reason: str) -> None:
        """نهاية كل مسار: النافذة تعود، السجل يُغلق، الجملة تصل."""
        if self._closed:
            return
        self._closed = True
        self.note = note
        try:
            self._restore()
        finally:
            self._log(
                "step", "capture_closed", ok=True, detail=f"reason={reason} log={self.log_path}"
            )
            if self.recorder is not None:
                with contextlib.suppress(Exception):
                    self.recorder.close()
            if note:
                with contextlib.suppress(Exception):
                    self.toast(note, True)
