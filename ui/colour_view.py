"""نافذة الالتقاط: الصورة الملتقطة، وحدّ التشابه، والصور الأقرب لوناً.

لا شريط تقدّم ولا دفعات ولا إيقاف: البصمة اللونية تُقرأ من المكتبة بلا أن
تُفتح صورة واحدة، فما يظهر هنا يظهر كاملاً في اللحظة نفسها، والزر الوحيد
إغلاق. والحدّ هو نفسه الذي في التفاصيل، لأنه الصف نفسه من الكود.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import flet as ft

from ui import colour_list
from ui.theme import BORDER, CARD, TEXT

WIDTH = 560
CROP_HEIGHT = 150


class ColourView:
    """حوار الالتقاط: ما التُقط، والحدّ، وما يشبهه لوناً."""

    def __init__(
        self,
        page: Any,
        *,
        crop_path: str,
        threshold: float,
        on_pick: Callable[[str], None],
        on_threshold: Callable[[float], None],
        on_close: Callable[[], None],
    ) -> None:
        self.page = page
        self.crop_path = crop_path
        self.threshold = threshold
        self.on_pick = on_pick
        self.on_threshold = on_threshold
        self.on_close = on_close
        self.items: list[colour_list.ColourItem] = []
        self.message = ""
        self.crop = ft.Image(
            src=crop_path,
            height=CROP_HEIGHT,
            fit=ft.BoxFit.CONTAIN,
            border_radius=8,
        )
        self.body = ft.Column([], spacing=10, tight=True)
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("البحث باللون من الالتقاط", size=15),
            content=ft.Container(width=WIDTH, content=self.body),
            actions=[
                ft.TextButton(content=ft.Text("إغلاق"), on_click=self._close)
            ],
        )

    # ---- العرض ---------------------------------------------------------
    def open(self) -> None:
        self._render()
        show = getattr(self.page, "show_dialog", None)
        if show is not None:
            show(self.dialog)

    def show(
        self,
        items: list[colour_list.ColourItem],
        threshold: float,
        message: str = "",
    ) -> None:
        """النتيجة كاملة: القائمة، والحدّ الذي جعلها، والجملة إن لم توجد."""
        self.items = items
        self.threshold = threshold
        self.message = message
        self._render()
        self._update()

    def _render(self) -> None:
        head: list[ft.Control] = [
            ft.Container(
                content=self.crop,
                bgcolor=CARD,
                border=ft.Border.all(1, BORDER),
                border_radius=10,
                padding=6,
            )
        ]
        if self.message:
            head.append(ft.Text(self.message, size=12, color=TEXT))
        self.body.controls = [
            *head,
            ft.Divider(height=1, color=BORDER),
            *colour_list.colour_panel(
                self.items,
                threshold=self.threshold,
                on_open=self._pick,
                on_threshold=self._threshold_changed,
            ),
        ]

    def _threshold_changed(self, value: float) -> None:
        """الشريط يعيد البحث بالصورة الملتقطة نفسها، لا بالتقاط جديد."""
        self.threshold = float(value)
        self.on_threshold(self.threshold)

    def _pick(self, rel_path: str) -> None:
        self.on_pick(rel_path)

    def close(self) -> None:
        """إغلاق من خارج النافذة: بعد اختيار نتيجة، أو عند نهاية الالتقاط."""
        self._close()

    def _close(self, _event: Any = None) -> None:
        pop = getattr(self.page, "pop_dialog", None)
        if pop is not None:
            pop()
        self.on_close()

    def _update(self) -> None:
        update = getattr(self.page, "update", None)
        if update is not None:
            update()
