"""نافذة البحث: تظهر فور الاختيار، تقول ما يجري، وتُغلق في أي لحظة.

فليت 1.1.4 يقود نافذة نظام واحدة، فالنافذة هنا سطح مستقل داخل نافذة البرنامج:
عنوانه، والصورة الملتقطة، وسطر يقول ما يفعله الآن بالأرقام لا مؤشراً صامتاً،
وشريط تقدّم، وزر إلغاء يعمل أثناء البحث، ثم النتيجة أو عدمها في المكان نفسه.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import flet as ft

from core import (
    SEARCH_BATCH_DEFAULT,
    SEARCH_BATCH_MAX,
    SEARCH_BATCH_MIN,
    SEARCH_RESULTS_DEFAULT,
    SearchSettings,
    duration_count,
    isolate_rtl,
    photo_count,
    progress_count,
    result_count,
)
from ui.base import rtl_progress_bar
from ui.theme import BORDER, CARD, MUTED, TEXT

WIDTH = 560
CROP_HEIGHT = 190
# الوقت الباقي لا يُقال قبل دفعة كاملة وثانية قياس: الرقم من قياس لا من تخمين.
MIN_RATE_SAMPLES = 100
MIN_RATE_SECONDS = 1.0


def _number(value: object, fallback: int) -> int:
    """رقم من حقل نصّي، وما لا يُقرأ يُردّ إلى الافتراضي لا إلى صفر."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def batch_note_text(number: int) -> str:
    """كلام عادي عن الدفعة: تحذير فوق المئة، وحدّ صريح فوق الألف، لا قصّ صامت."""
    if number > SEARCH_BATCH_MAX:
        return isolate_rtl(
            f"الحد الأقصى {photo_count(SEARCH_BATCH_MAX)}؛ سأستخدم "
            f"{photo_count(SEARCH_BATCH_MAX)} مهما كتبت أكثر."
        )
    if number > SEARCH_BATCH_DEFAULT:
        return isolate_rtl(
            f"سيفتح {photo_count(number)} في المرة الواحدة، "
            "فوق المئة؛ قد يبطؤ البحث على الأجهزة الضعيفة."
        )
    if number < SEARCH_BATCH_MIN:
        return isolate_rtl(f"أقل دفعة {photo_count(SEARCH_BATCH_MIN)}؛ سأستخدمها.")
    return ""


def in_force_text(settings: SearchSettings) -> str:
    """سطر واحد يقول أيّ الحدّين نافذ الآن، فلا شيء سارٍ بصمت."""
    batch = f"دفعة {photo_count(settings.batch)}"
    if settings.budget_on:
        budget = f"وحدّ زمني {duration_count(settings.budget_seconds)}"
    else:
        budget = "وبلا حدّ زمني"
    originals = "، والتحقق من الأصل" if settings.originals else ""
    return isolate_rtl(f"الآن: {batch}، {budget}{originals}.")


def _ms(value: float) -> str:
    """زمن بالمللي ثانية لا يُقرأ صفراً وهو ليس صفراً."""
    return f"{value:.2f}" if value < 1 else f"{value:.1f}"


def measure_text(measured: dict, settings: SearchSettings | None) -> str:
    """ما قِيس على الجهاز، وسبب الأرقام التلقائية، بكلام يُفهم لا بأسماء داخلية."""
    thumb = float(measured.get("thumb_ms", 0.0) or 0.0)
    original = float(measured.get("original_ms", 0.0) or 0.0)
    rows = float(measured.get("rows_per_second", 0.0) or 0.0)
    photos = int(measured.get("photos", 0) or 0)
    if thumb <= 0:
        return "لم أتمكن من قياس فتح المصغرة على هذا الجهاز."
    per_second = int(round(1000.0 / thumb))
    batch = settings.batch if settings is not None else 100
    if settings is not None and settings.budget_on:
        span = duration_count(settings.budget_seconds)
        budget = f"ووضعت حدّاً زمنياً {span} لأن الجهاز أبطأ من ذلك."
    else:
        budget = "ولم أضع حدّاً زمنياً لأن الجهاز سريع بما يكفي."
    return isolate_rtl(
        f"قِست على {photo_count(photos)} من صورك: فتح المصغرة {_ms(thumb)} مللي، "
        f"وفتح الأصل {_ms(original)} مللي، ومقارنة {rows:,.0f} بصمة في الثانية. "
        f"ثانية واحدة تسع نحو {photo_count(per_second)}، فاخترت دفعة "
        f"{photo_count(batch)}، {budget}"
    )


def coverage_text(stats: dict | None, photos: int) -> str:
    """كم صورة فُحصت فعلاً من كم.

    «بحثت في المكتبة» وحدها تُوهم بتغطية كاملة: هنا يُقال العدد الذي قُورن
    فعلاً مقابل العدد الذي في المكتبة.
    """
    total = int((stats or {}).get("photos", 0)) or photos
    if total <= 0:
        return ""
    checked = int((stats or {}).get("checked", 0))
    return isolate_rtl(f"فحصت {photo_count(checked)} من {photo_count(total)}")


class SearchView:
    """سطح البحث: صورة، وحالة، وشريط، ونتيجة، وزر واحد يتحوّل من إلغاء إلى إغلاق."""

    def __init__(
        self,
        page: Any,
        *,
        crop_path: str,
        on_cancel: Callable[[], None],
        on_close: Callable[[], None],
        tile_builder: Callable[[Any, Callable[[str], None]], ft.Control] | None = None,
        on_pick: Callable[[str], None] | None = None,
        settings: SearchSettings | None = None,
        on_settings: Callable[[dict | None], SearchSettings | None] | None = None,
        measure: Callable[[Callable[[dict], None]], None] | None = None,
    ) -> None:
        self.page = page
        self.crop_path = crop_path
        self.on_cancel = on_cancel
        self.on_close = on_close
        self.tile_builder = tile_builder
        self.on_pick = on_pick
        self.settings = settings
        self.on_settings = on_settings
        self.measure = measure
        self._measured: dict = {}
        self.finished = False
        self.cancelled = False
        self._phase = ""
        self._started = time.monotonic()
        self._from = 0
        self.crop = ft.Image(
            src=crop_path,
            height=CROP_HEIGHT,
            fit=ft.BoxFit.CONTAIN,
            border_radius=8,
        )
        self.status = ft.Text("أجهّز البحث…", size=13, color=TEXT)
        self.detail = ft.Text("", size=11, color=MUTED)
        self.bar = rtl_progress_bar(None)
        self.results = ft.Column([], spacing=8, tight=True, scroll=ft.ScrollMode.AUTO)
        self.label = ft.Text("إلغاء")
        self.button = ft.TextButton(content=self.label, on_click=self._on_button)
        self.advanced = ft.TextButton(
            content=ft.Text("إعدادات متقدمة"), on_click=self._open_advanced
        )
        self.body = ft.Column(
            [
                ft.Container(
                    content=self.crop,
                    bgcolor=CARD,
                    border=ft.Border.all(1, BORDER),
                    border_radius=10,
                    padding=6,
                ),
                self.status,
                self.bar,
                self.detail,
                self.results,
            ],
            spacing=10,
            tight=True,
        )
        self.container = ft.Container(width=WIDTH, content=self.body)
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("البحث في المكتبة", size=15),
            content=self.container,
            actions=[self.button, self.advanced],
        )

    # ---- العرض ---------------------------------------------------------
    def open(self) -> None:
        show = getattr(self.page, "show_dialog", None)
        if show is not None:
            show(self.dialog)

    def progress(self, phase: str, done: int, total: int) -> None:
        """ما يجري الآن، وكم فُحص من كم، والوقت الباقي إن قِيس فعلاً."""
        if self.finished:
            return
        now = time.monotonic()
        if phase != self._phase:
            self._phase = phase
            self._started = now
            self._from = done
        if phase == "scan":
            self.status.value = f"أقرأ بصمات المكتبة: {progress_count(done, total)}"
            self.detail.value = ""
        else:
            self.status.value = f"أقارن المرشحين: {progress_count(done, total)}"
            self.detail.value = self._remaining(now, done, total)
        self.bar.value = (done / total) if total else None
        self._update()

    def _remaining(self, now: float, done: int, total: int) -> str:
        """الوقت الباقي من قياس فعلي: لا يُقال قبل دفعة كاملة وثانية."""
        passed = now - self._started
        measured = done - self._from
        if measured < MIN_RATE_SAMPLES or passed < MIN_RATE_SECONDS or done >= total:
            return ""
        rate = measured / passed
        if rate <= 0:
            return ""
        return isolate_rtl(f"بقي نحو {duration_count((total - done) / rate)}")

    def found(self, outcome: Any, photos: int, stats: dict | None = None) -> None:
        self.finished = True
        count = len(outcome.matches)
        self.status.value = isolate_rtl(f"وجدت {result_count(count)}.")
        self.detail.value = coverage_text(stats, photos)
        self.bar.value = 1
        self._show_matches(outcome)
        self._finish_buttons()

    def message(self, text: str, photos: int, stats: dict | None = None) -> None:
        """جملة واحدة داخل النافذة: لا مطابقة، أو سبب توقف البحث."""
        self.finished = True
        self.status.value = text
        self.detail.value = coverage_text(stats, photos)
        self.bar.value = 0
        self._finish_buttons()

    def stopped_early(
        self, outcome: Any, stats: dict | None = None, by_time: bool = False
    ) -> None:
        """توقّف قبل النهاية: ما تأكّد يبقى، والعدد يقول ما فُحص فعلاً."""
        self.finished = True
        self.cancelled = True
        checked = int((stats or {}).get("checked", 0))
        total = int((stats or {}).get("photos", 0))
        if total > 0:
            head = "انتهى الوقت المحدد" if by_time else "أوقفت البحث"
            self.status.value = isolate_rtl(
                f"{head} بعد فحص {photo_count(checked)} من {photo_count(total)}."
            )
            self.bar.value = checked / total
        else:
            self.status.value = "انتهى الوقت المحدد." if by_time else "أوقفت البحث."
            self.bar.value = 0
        self.detail.value = ""
        self._show_matches(outcome)
        self._finish_buttons()

    def _show_matches(self, outcome: Any) -> None:
        if self.tile_builder is None:
            return
        self.results.controls = [
            ft.Row(
                [self.tile_builder(match, self._pick) for match in outcome.matches[:12]],
                wrap=True,
                spacing=8,
                run_spacing=8,
            )
        ]

    def stopped(self) -> None:
        self.cancelled = True
        self.message("أوقفت البحث.", 0)

    def close(self) -> None:
        pop = getattr(self.page, "pop_dialog", None)
        if pop is not None:
            pop()
        self.on_close()


    # ---- الإعدادات المتقدمة ---------------------------------------------
    def _open_advanced(self, _event: Any = None) -> None:
        """يفتح لوحة الإعدادات في الحوار نفسه، فلا تتراكم حوارات فوق بعضها.

        وتُفتح بعد نهاية البحث أيضاً: الحارس الذي كان يمنعها جعل الزر يبدو
        معطّلاً في اللحظة التي يُطلب فيها أكثر ما يُطلب - بعد نتيجة أو بلاها.
        """
        self.container.content = self._build_panel()
        # اللوحة فيها حفظ ورجوع في آخرها؛ لو بقيت أزرار الحوار لظهر «رجوع» مرتين.
        self.dialog.actions = []
        self._update()

    def _close_advanced(self, _event: Any = None) -> None:
        self.container.content = self.body
        self.dialog.actions = [self.button, self.advanced]
        self._update()

    def _build_panel(self) -> ft.Column:
        settings = self.settings or SearchSettings(
            batch=100, budget_seconds=0, results=SEARCH_RESULTS_DEFAULT, originals=False
        )
        self.batch_auto = ft.Switch(
            label="تلقائي", value=settings.batch_auto, on_change=self._on_batch_mode
        )
        self.batch_field = ft.TextField(
            value=str(settings.batch),
            width=90,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
            disabled=settings.batch_auto,
            on_change=self._on_batch_number,
        )
        self.batch_note = ft.Text("", size=10, color=MUTED)
        self.budget_auto = ft.Switch(
            label="تلقائي", value=settings.budget_auto, on_change=self._on_budget_mode
        )
        self.budget_field = ft.TextField(
            value=str(settings.budget_seconds),
            width=90,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
            disabled=settings.budget_auto,
        )
        self.results_field = ft.TextField(
            value=str(settings.results),
            width=90,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        self.originals = ft.Switch(
            label="التحقق من الأصل بدل المصغرة", value=settings.originals
        )
        self.in_force = ft.Text(in_force_text(settings), size=11, color=MUTED)
        self.measure_text = ft.Text("", size=10, color=MUTED)
        self.measure_button = ft.TextButton(
            content=ft.Text("قِس جهازي"), on_click=self._on_measure
        )
        self.back = ft.TextButton(
            content=ft.Text("رجوع"), on_click=self._close_advanced
        )
        self.save_button = ft.TextButton(
            content=ft.Text("حفظ"), on_click=self._on_save
        )
        self._on_batch_number(None)
        return ft.Column(
            [
                self.in_force,
                ft.Text("أقصى عدد صور في الدفعة", size=12, color=TEXT),
                ft.Row([self.batch_auto, self.batch_field], spacing=8),
                self.batch_note,
                ft.Text("أقصى مدة للبحث بالثواني", size=12, color=TEXT),
                ft.Row([self.budget_auto, self.budget_field], spacing=8),
                ft.Text(
                    "صفر يعني بلا حدّ. إذا انتهى الوقت يتوقف ويقول كم صورة فحص.",
                    size=10,
                    color=MUTED,
                ),
                ft.Text("عدد النتائج", size=12, color=TEXT),
                self.results_field,
                ft.Row([self.originals], spacing=8),
                ft.Text(
                    "فتح الأصل أبطأ من المصغرة وأدقّ قليلاً، والافتراضي المصغرة.",
                    size=10,
                    color=MUTED,
                ),
                ft.Row([self.measure_button], spacing=8),
                self.measure_text,
                ft.Row([self.save_button, self.back], spacing=8),
            ],
            spacing=8,
            tight=True,
            scroll=ft.ScrollMode.AUTO,
        )

    def _on_batch_mode(self, _event: Any) -> None:
        self.batch_field.disabled = bool(self.batch_auto.value)
        self._on_batch_number(None)
        self._update()

    def _on_budget_mode(self, _event: Any) -> None:
        self.budget_field.disabled = bool(self.budget_auto.value)
        self._update()

    def _on_batch_number(self, _event: Any) -> None:
        """فوق المئة يُقال بالكلام العادي ماذا سيحدث، لا رقم مجرّد."""
        if self.batch_auto.value:
            self.batch_note.value = ""
        else:
            number = _number(self.batch_field.value, SEARCH_BATCH_DEFAULT)
            self.batch_note.value = batch_note_text(number)
        self._update()

    def _on_measure(self, _event: Any) -> None:
        if self.measure is None:
            return
        self.measure_text.value = "أقيس جهازك على صورك…"
        self._update()
        self.measure(self._measured_arrived)

    def _measured_arrived(self, measured: dict) -> None:
        """أرقام حقيقية من جهاز المستخدم، ومعها سبب الأرقام التلقائية."""
        self._measured = measured or {}
        if not measured:
            self.measure_text.value = "تعذّر القياس الآن. جرّب بعد اكتمال الفهرس."
            self._update()
            return
        if self.on_settings is not None:
            refreshed = self.on_settings(None)
            if refreshed is not None:
                self.settings = refreshed
                self.in_force.value = in_force_text(refreshed)
        self.measure_text.value = measure_text(measured, self.settings)
        self._update()

    def _on_save(self, _event: Any) -> None:
        values = {
            "search_batch": (
                "auto" if self.batch_auto.value else _number(self.batch_field.value, 100)
            ),
            "search_budget": (
                "auto"
                if self.budget_auto.value
                else _number(self.budget_field.value, 0)
            ),
            "search_results": _number(self.results_field.value, SEARCH_RESULTS_DEFAULT),
            "search_originals": bool(self.originals.value),
        }
        if self.on_settings is not None:
            refreshed = self.on_settings(values)
            if refreshed is not None:
                self.settings = refreshed
                self.in_force.value = in_force_text(refreshed)
        self._close_advanced()

    # ---- الداخل --------------------------------------------------------
    def _searched(self, photos: int) -> str:
        if photos <= 0:
            return ""
        return isolate_rtl(f"بحثت في {photo_count(photos)}")

    def _finish_buttons(self) -> None:
        self.label.value = "إغلاق"
        self._update()

    def _pick(self, rel_path: str) -> None:
        self.close()
        if self.on_pick is not None:
            self.on_pick(rel_path)

    def _on_button(self, _event: Any) -> None:
        if self.finished:
            self.close()
        else:
            self.label.value = "أوقف…"
            self.status.value = "أوقف البحث…"
            self._update()
            self.on_cancel()

    def _update(self) -> None:
        update = getattr(self.page, "update", None)
        if update is not None:
            update()
