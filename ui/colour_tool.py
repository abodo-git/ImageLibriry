"""أداة مقارنة الألوان: مربعات لون، واحد منها أصل، والباقي يُقاس إليه.

المقياس هو نفسه المستعمل في الترتيب اللوني للصور، لأن اللون هنا يُكتب بصمة
4x4 موحّدة وتُقاس بالدالة نفسها. الالتقاط يعيد استعمال اختيار المنطقة نفسه:
النافذة تُخفى، يُسحب مستطيل، ثم يُقرأ متوسط ما فيه.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from typing import Any

import flet as ft

import capture
import selector
from core import ColourSquare, ColourTool
from ui.theme import BORDER, CARD, MUTED, TEXT

WIDTH = 620
HIDE_SETTLE_SECONDS = 0.6
GONE_SETTLE_SECONDS = 0.3
SQUARE = 64

NOTE = (
    "الرقم مسافة لونية إلى الأصل: أصغرها أقرب. وهو المقياس نفسه المستعمل في"
    " ترتيب الصور بالألوان، فما يعني 10 هنا يعني 10 هناك."
)


class ColourToolView:
    """نافذة المقارنة: مربع لكل لون، وأصل واحد يُقاس إليه الباقي."""

    def __init__(
        self,
        page: Any,
        *,
        tool: ColourTool,
        on_pick: Callable[[int], None],
        on_close: Callable[[], None],
    ) -> None:
        self.page = page
        self.tool = tool
        self.on_pick = on_pick
        self.on_close = on_close
        self.body = ft.Column([], spacing=12, tight=True)
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("مقارنة الألوان", size=15),
            content=ft.Container(width=WIDTH, content=self.body),
            actions=[
                ft.TextButton(content=ft.Text("إغلاق"), on_click=self._close)
            ],
        )

    def open(self) -> None:
        self.refresh()
        show = getattr(self.page, "show_dialog", None)
        if show is not None:
            show(self.dialog)

    # ---- البناء ---------------------------------------------------------
    def refresh(self) -> None:
        distances = dict(self.tool.comparisons())
        squares = [
            self._square(index, square, distances.get(index, 0.0))
            for index, square in enumerate(self.tool.squares)
        ]
        self.body.controls = [
            ft.Text(NOTE, size=11, color=MUTED),
            ft.Row(squares, wrap=True, spacing=10, run_spacing=10),
            ft.Row(
                [
                    ft.FilledButton(
                        content=ft.Text("إضافة لون"),
                        icon=ft.Icons.ADD,
                        on_click=lambda _event: self._add(),
                    )
                ]
            ),
        ]
        update = getattr(self.page, "update", None)
        if update is not None:
            update()

    def _square(self, index: int, square: ColourSquare, distance: float) -> ft.Control:
        is_reference = index == self.tool.reference
        lines: list[ft.Control] = [
            ft.Row(
                [
                    ft.Text(square.hex, size=12, weight=ft.FontWeight.W_600, color=TEXT),
                    ft.Container(expand=True),
                    ft.Container(
                        content=ft.Text(
                            "الأصل" if is_reference else "اجعله أصلاً",
                            size=10,
                            color=TEXT if is_reference else MUTED,
                        ),
                        bgcolor="#E2E8F0" if is_reference else None,
                        border_radius=6,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=3),
                        on_click=None if is_reference else (
                            lambda _event, at=index: self._reference(at)
                        ),
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Text(square.rgb_text, size=11, color=MUTED),
            ft.Text(
                "المسافة 0.0" if is_reference else f"المسافة {distance:.1f}",
                size=11,
                color=TEXT if is_reference else MUTED,
            ),
            ft.Row(
                [
                    ft.TextButton(
                        content=ft.Text("التقاط لون"),
                        icon=ft.Icons.COLORIZE,
                        on_click=lambda _event, at=index: self.on_pick(at),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.DELETE_OUTLINE,
                        icon_size=16,
                        tooltip="حذف هذا اللون",
                        disabled=len(self.tool.squares) <= 1,
                        on_click=lambda _event, at=index: self._remove(at),
                    ),
                ],
                spacing=2,
            ),
        ]
        return ft.Container(
            width=186,
            padding=10,
            bgcolor=CARD,
            border=ft.Border.all(2 if is_reference else 1, TEXT if is_reference else BORDER),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Container(
                        height=SQUARE,
                        border_radius=10,
                        bgcolor=square.hex,
                        border=ft.Border.all(1, BORDER),
                    ),
                    *lines,
                ],
                spacing=6,
                tight=True,
            ),
        )

    # ---- الأفعال ---------------------------------------------------------
    def _add(self) -> None:
        self.tool.add((255, 255, 255))
        self.refresh()

    def _remove(self, index: int) -> None:
        self.tool.remove(index)
        self.refresh()

    def _reference(self, index: int) -> None:
        self.tool.set_reference(index)
        self.refresh()

    def set_colour(self, index: int, rgb: tuple[int, int, int]) -> None:
        self.tool.set(index, rgb)
        self.refresh()

    def close(self) -> None:
        self._close()

    def _close(self, _event: Any = None) -> None:
        pop = getattr(self.page, "pop_dialog", None)
        if pop is not None:
            pop()
        self.on_close()


class ColourPickFlow:
    """يخفي النافذة، يترك المستخدم ينقر نقطة، ويعيد لون بكسلها.

    نقرة واحدة: لا مستطيل يُسحب ولا متوسط يُحسب، فما يظهر هو البكسل الذي
    تحت المؤشر تماماً.
    """

    def __init__(
        self,
        page: Any,
        *,
        on_picked: Callable[[tuple[int, int, int] | None, str], None],
        on_ui: Callable[[Callable[[], None]], None],
        select: Callable[[], Any] | None = None,
        grabber: Callable[[capture.Rect], Any] | None = None,
        layout_provider: Callable[[], capture.Layout] | None = None,
    ) -> None:
        self.page = page
        self.on_picked = on_picked
        self.on_ui = on_ui
        self.select = select or selector.select_point
        self.region_grabber = grabber or capture.grab
        self.layout_provider = layout_provider or capture.monitors

    def start(self) -> None:
        window = getattr(self.page, "window", None)
        # إخفاء النافذة قبل الالتقاط: لو تعذّر (نافذة أُغلقت في هذه اللحظة)
        # فلا شيء يُفعل به، والالتقاط يمضي - وفشل الإخفاء لا يُبلَّغ لأنه لا
        # يعطّل عملاً يريده المستخدم.
        with contextlib.suppress(Exception):
            if window is not None:
                window.visible = False
            self.page.update()
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        rgb: tuple[int, int, int] | None = None
        message = ""
        try:
            time.sleep(HIDE_SETTLE_SECONDS)
            point = self.select()
            if point is not None:
                time.sleep(GONE_SETTLE_SECONDS)
                layout = self.layout_provider()
                rgb, message = capture.pick_colour(
                    layout, point, grabber=self.region_grabber
                )
        except Exception:  # noqa: BLE001 - كل فشل هنا جملة، لا استثناء
            rgb, message = None, capture.CaptureError("grab_failed").message
        finally:
            self.on_ui(self._restore)
            self.on_ui(lambda: self.on_picked(rgb, message))

    def _restore(self) -> None:
        window = getattr(self.page, "window", None)
        # الإظهار بعد الالتقاط: لو أُغلقت النافذة فلا نافذة تُظهر، والفشل
        # هنا لا يمنع تسليم اللون الذي التُقط.
        with contextlib.suppress(Exception):
            if window is not None:
                window.visible = True
            self.page.update()
