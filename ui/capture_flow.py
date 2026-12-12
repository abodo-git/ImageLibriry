"""الالتقاط بنافذة tkinter: يخفي البرنامج، يختار المستخدم منطقة، ثم يبحث.

الترتيب: إخفاء نافذة Flet، نافذة tk تملك الفأر وتعيد المنطقة، تُغلق، تُصوَّر
المنطقة من الشاشة كما هي، يعود البرنامج، ثم تُقارن بصمتها اللونية بما في
المكتبة ويُعرض ما وُجد في حوار.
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

import capture
import selector
from core import picture_source
from ui import colour_list
from ui.colour_view import ColourView

HIDE_SETTLE_SECONDS = 0.6
# ما يُعرض من الصور القريبة لوناً: صف واحد يتمرر، لا جدار صور.
COLOUR_LIMIT = 12
# بعد إغلاق نافذة tk يحتاج DWM إطاراً ليزيلها قبل أن نصوّر.
GONE_SETTLE_SECONDS = 0.3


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


class CaptureFlow:
    def __init__(
        self,
        page: Any,
        library: Any,
        *,
        on_pick: Callable[[str], None],
        on_ui: Callable[[Callable[[], None]], None],
        toast: Callable[[str, bool], None],
        recorder: Any = None,
        select: Callable[[], selector.Box | None] | None = None,
        region_grabber: Callable[[capture.Rect], Any] | None = None,
        layout_provider: Callable[[], capture.Layout] | None = None,
        dpi_mode: str = "",
        opened_at: float | None = None,
    ) -> None:
        self.page = page
        self.library = library
        self.on_pick = on_pick
        self.on_ui = on_ui
        self.toast = toast
        self.recorder = recorder
        self.select = select or selector.select_region
        self.region_grabber = region_grabber or capture.grab
        self.layout_provider = layout_provider or capture.monitors
        self.dpi_mode = dpi_mode
        self.opened_at = opened_at
        self.log_path = str(getattr(recorder, "path", "") or "")
        self.thread: threading.Thread | None = None
        self.view: ColourView | None = None
        # الصورة الملتقطة والمستطيل يبقيان للشريط: تغيير الحدّ يعيد البحث
        # على الصورة نفسها، لا يطلب من المستخدم أن يلتقط مرة أخرى.
        self._shot: Any = None
        self._rect: capture.Rect | None = None
        # حدّ التشابه يبدأ من حدّ المكتبة، ويبقى في هذه النافذة وحدها.
        self.threshold = self.library.colour_threshold()
        self._crop_path = ""
        self._photos = 0
        self._hidden = False
        self._restored = False
        self._closed = False
        self.note = ""

    # ---- السجل ---------------------------------------------------------
    def _log(self, method: str, *args: Any, **kwargs: Any) -> None:
        if self.recorder is None:
            return
        # السجل لا يُسقط الالتقاط: سطر تشخيصي تعذّر (أو دالة غابت من الكاتب)
        # لا يُلغي التقاطاً يعمله المستخدم، و``Recorder`` نفسه يكتب فشله.
        with contextlib.suppress(Exception):
            getattr(self.recorder, method)(*args, **kwargs)

    # ---- البدء (خيط الواجهة) -------------------------------------------
    def start(self) -> None:
        window = getattr(self.page, "window", None)
        # العدد يُقرأ على خيط الواجهة: اتصال SQLite لا يُستعمل من خيط آخر.
        self._photos = self._photo_count()
        try:
            layout = self.layout_provider()
            reason = capture.unsupported_reason(layout)
            self._log("environment", dpi_mode=self.dpi_mode, monitors=layout.monitors)
            if reason is not None:
                self._finish(reason, "unsupported")
                return
            self._layout = layout
            # إخفاء النافذة قبل التصوير: لو تعذّر (نافذة أُغلقت) مضى الالتقاط،
            # وفشل الإخفاء لا يُبلَّغ لأنه لا يعطّل عملاً مطلوباً.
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
        # البرنامج يعود قبل المقارنة: المستخدم يرى أن شيئاً يحدث.
        self._on_ui(self._restore)
        if shot is None:
            return failure or capture.CaptureError.MESSAGES["grab_failed"], "grab_failed"
        self._shot = shot
        self._rect = rect
        # النافذة تُفتح قبل المقارنة لا بعدها: الصورة الملتقطة تُعرض فوراً.
        self._crop_path = self._save_crop(shot)
        self._on_ui(self._open_view)
        self._on_ui(self._search)
        return "", "searched"

    def _search(self) -> None:
        """يقارن بصمة الصورة الملتقطة بالمكتبة، ثم يعرض القائمة كاملة.

        يقع على خيط الواجهة: ما يفعله سؤال واحد على أعمدة محسوبة سلفاً، لا
        يفتح صورة ولا يمرّ على ملف، واتصال SQLite لا يُستعمل من خيط آخر.
        ويُعاد بلا تصوير جديد: الشريط يغيّر الحدّ، والصورة هي هي.
        """
        shot, rect = self._shot, self._rect
        if shot is None or rect is None:
            return

        def grabber(chosen: capture.Rect) -> Any:
            dx, dy = chosen.left - rect.left, chosen.top - rect.top
            return shot.crop((dx, dy, dx + chosen.width, dy + chosen.height))

        started = time.monotonic()
        outcome = capture.capture_colour(
            self._layout,
            rect,
            self.library,
            threshold=self.threshold,
            limit=COLOUR_LIMIT,
            grabber=grabber,
        )
        self._log(
            "step",
            "search",
            seconds=time.monotonic() - started,
            count=len(outcome.matches),
            ok=outcome.state == "found",
            detail=f"state={outcome.state} threshold={self.threshold:.0f}",
        )
        self._view_show(outcome)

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
        try:
            return int(len(self.library.entries))
        except Exception:  # noqa: BLE001 - العدد معلومة إضافية لا شرط
            return 0

    def _open_view(self) -> None:
        self.view = ColourView(
            self.page,
            crop_path=self._crop_path,
            threshold=self.threshold,
            on_pick=self._pick_result,
            on_threshold=self._threshold_changed,
            on_close=self._forget_crop,
        )
        self.view.open()

    def _threshold_changed(self, value: float) -> None:
        """الشريط: رقم جديد على الصورة الملتقطة نفسها، بلا التقاط جديد."""
        self.threshold = float(value)
        self._search()

    def _view_show(self, outcome: capture.ColourOutcome) -> None:
        if self.view is None:
            return
        message = "" if outcome.state == "found" else outcome.message
        self.view.show(self._colour_items(outcome.matches), self.threshold, message)

    def _colour_items(self, found: list[tuple[str, float]]) -> list[colour_list.ColourItem]:
        """ما يُعرض: الاسم والمصغرة والمسافة، من المكتبة نفسها لا من نسخة."""
        items: list[colour_list.ColourItem] = []
        for rel_path, distance in found:
            entry = self.library.entries.get(rel_path)
            if entry is None:
                continue
            items.append(
                colour_list.ColourItem(
                    rel_path, entry.name, picture_source(entry), distance
                )
            )
        return items

    def _pick_result(self, rel_path: str) -> None:
        if self.view is not None:
            self.view.close()
        # فتح الصورة بعد النقر على نتيجة: النافذة أُغلقت بالفعل، ورفع الخطأ
        # من هنا يُسقط الالتقاط كلّه بعد أن أُنجز.
        with contextlib.suppress(Exception):
            self.on_pick(rel_path)

    def _forget_crop(self) -> None:
        if self._crop_path:
            # ملف مؤقت: لو تعذّر حذفه (مقفول من عملية أخرى) فلا شيء يُفعل به،
            # وهو في مجلد مؤقت ينظّفه النظام.
            with contextlib.suppress(OSError):
                Path(self._crop_path).unlink(missing_ok=True)
            self._crop_path = ""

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
        # إظهار النافذة بعد الالتقاط: لو أُغلقت فلا نافذة تُظهر، ولا يجوز أن
        # يمنع ذلك إغلاق الالتقاط وتحرير حالته.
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
                # إغلاق ملف السجل: فشله لا يغيّر نتيجة الالتقاط، وما كُتب فيه
                # كُتب بالفعل.
                with contextlib.suppress(Exception):
                    self.recorder.close()
            if note:
                # رسالة عابرة: النافذة قد تكون أُغلقت، ورسالة لا تُعرض ليست
                # سبباً لإسقاط الإغلاق.
                with contextlib.suppress(Exception):
                    self.toast(note, True)
