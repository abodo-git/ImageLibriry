"""الالتقاط بنافذة tkinter: يخفي البرنامج، يختار المستخدم منطقة، ثم يبحث.

الترتيب: إخفاء نافذة Flet، نافذة tk تملك الفأر وتعيد المنطقة، تُغلق، تُصوَّر
المنطقة من الشاشة كما هي، يعود البرنامج، ثم يُبحث ويُعرض ما وُجد في حوار.
عودة نافذة Flet في ``finally`` على كل طريق: استثناء في خيط tk لا يترك
برنامجاً مخفياً.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import flet as ft

import capture
import selector
import tiles
from core import result_count
from ui.theme import BORDER, CARD, MUTED, TEXT

HIDE_SETTLE_SECONDS = 0.6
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

        def grabber(chosen: capture.Rect):
            dx, dy = chosen.left - rect.left, chosen.top - rect.top
            return shot.crop((dx, dy, dx + chosen.width, dy + chosen.height))

        searched = time.monotonic()
        outcome = capture.capture_and_search(
            self._layout, rect, self.index, grabber=grabber, indexing=self.indexing()
        )
        self._log(
            "step",
            "search",
            seconds=time.monotonic() - searched,
            count=len(outcome.matches),
            ok=outcome.state == "found",
            detail=f"state={outcome.state}",
        )
        if outcome.state == "found":
            self._on_ui(lambda: self._show_results(outcome))
            return "", "found"
        return outcome.message, f"state_{outcome.state}"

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

    def _show_results(self, outcome: capture.Outcome) -> None:
        share = outcome.level or 1.0
        count = len(outcome.matches)
        of_photo = "" if share >= 0.999 else " من الصورة"
        title = f"طابق {share_text(share)}{of_photo}، و{result_count(count)}."

        def pick(rel_path: str) -> None:
            with contextlib.suppress(Exception):
                self.page.pop_dialog()
            self.on_pick(rel_path)

        row = ft.Row(
            [result_tile(self.index, match, pick) for match in outcome.matches[:12]],
            wrap=True,
            spacing=8,
            run_spacing=8,
        )
        with contextlib.suppress(Exception):
            self.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text(title, size=15),
                    content=ft.Container(content=row, width=640),
                    actions=[
                        ft.TextButton("إغلاق", on_click=lambda _event: self.page.pop_dialog())
                    ],
                )
            )
