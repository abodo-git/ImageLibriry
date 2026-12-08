"""نافذة البحث: تظهر فور الاختيار، تقول ما يجري، وتُغلق في أي لحظة.

فليت 1.1.4 يقود نافذة نظام واحدة، فالنافذة هنا سطح مستقل داخل نافذة البرنامج:
عنوانه، والصورة الملتقطة، وسطر يقول ما يفعله الآن بالأرقام لا مؤشراً صامتاً،
وشريط تقدّم، وزر إلغاء يعمل أثناء البحث، ثم النتيجة أو عدمها في المكان نفسه.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import flet as ft

from core import isolate_rtl, photo_count, progress_count, result_count
from ui.base import rtl_progress_bar
from ui.theme import BORDER, CARD, MUTED, TEXT

WIDTH = 560
CROP_HEIGHT = 190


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
    ) -> None:
        self.page = page
        self.crop_path = crop_path
        self.on_cancel = on_cancel
        self.on_close = on_close
        self.tile_builder = tile_builder
        self.on_pick = on_pick
        self.finished = False
        self.cancelled = False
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
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("البحث في المكتبة", size=15),
            content=ft.Container(
                width=WIDTH,
                content=ft.Column(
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
                ),
            ),
            actions=[self.button],
        )

    # ---- العرض ---------------------------------------------------------
    def open(self) -> None:
        show = getattr(self.page, "show_dialog", None)
        if show is not None:
            show(self.dialog)

    def progress(self, phase: str, done: int, total: int) -> None:
        """ما يجري الآن: البصمات تُقرأ، أو المرشحون يُقارنون، بالعدد."""
        if self.finished:
            return
        if phase == "scan":
            self.status.value = f"أقرأ بصمات المكتبة: {progress_count(done, total)}"
        else:
            self.status.value = f"أقارن المرشحين: {progress_count(done, total)}"
        self.bar.value = (done / total) if total else None
        self._update()

    def found(self, outcome: Any, photos: int) -> None:
        self.finished = True
        count = len(outcome.matches)
        self.status.value = isolate_rtl(f"وجدت {result_count(count)}.")
        self.detail.value = self._searched(photos)
        self.bar.value = 1
        if self.tile_builder is not None:
            self.results.controls = [
                ft.Row(
                    [
                        self.tile_builder(match, self._pick)
                        for match in outcome.matches[:12]
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                )
            ]
        self._finish_buttons()

    def message(self, text: str, photos: int) -> None:
        """جملة واحدة داخل النافذة: لا مطابقة، أو سبب توقف البحث."""
        self.finished = True
        self.status.value = text
        self.detail.value = self._searched(photos)
        self.bar.value = 0
        self._finish_buttons()

    def stopped(self) -> None:
        self.cancelled = True
        self.message("أوقفت البحث.", 0)

    def close(self) -> None:
        pop = getattr(self.page, "pop_dialog", None)
        if pop is not None:
            pop()
        self.on_close()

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
