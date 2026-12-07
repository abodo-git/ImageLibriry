"""شاشة القص: السحب، التحديد، والحفظ."""

from __future__ import annotations

import flet as ft
from PIL import Image, ImageOps

from core import (
    Entry,
)
from ui.base import ScreenBase
from ui.theme import (
    ACCENT,
    CROP_MAX_WIDTH,
    MUTED,
)


class CropScreen(ScreenBase):
    """شاشة القص: السحب، التحديد، والحفظ."""

    def show_crop(self, entry: Entry, return_to_detail: bool, flash: str | None = None) -> None:
        self.current = entry
        self.return_to_detail = return_to_detail

        preview = self.library.preview_path(entry)
        with Image.open(preview) as image:
            preview_width, preview_height = image.size
        with Image.open(entry.path) as image:
            original = ImageOps.exif_transpose(image)
            original_width, original_height = original.size

        self._crop_source = (original_width, original_height)

        # نترك هامشاً للعنوان والأزرار حتى تظل الصورة كاملة داخل النافذة
        page_width = getattr(self.page, "width", None) or 1200
        page_height = getattr(self.page, "height", None) or 850
        max_width = min(CROP_MAX_WIDTH, max(320, page_width - 100))
        max_height = min(520, max(240, page_height - 340))
        scale = min(
            max_width / preview_width,
            max_height / preview_height,
            1.0,
        )
        display_width = max(1, round(preview_width * scale))
        display_height = max(1, round(preview_height * scale))
        self._crop_dims = (display_width, display_height)

        self.crop_rect = ft.Container(
            left=0,
            top=0,
            width=display_width,
            height=display_height,
            border=ft.Border.all(2, ACCENT),
            bgcolor=ft.Colors.with_opacity(0.14, ACCENT),
            border_radius=2,
        )
        self.selection_label = ft.Text("", size=12, color=MUTED)

        stack = ft.Stack(
            [
                ft.Image(
                    src=str(preview),
                    width=display_width,
                    height=display_height,
                    fit=ft.BoxFit.FILL,
                ),
                self.crop_rect,
            ],
            width=display_width,
            height=display_height,
        )

        gesture = ft.GestureDetector(
            content=stack,
            drag_interval=25,
            on_pan_start=self._crop_pan_start,
            on_pan_update=self._crop_pan_update,
        )

        def back(_event) -> None:
            if self.return_to_detail:
                self.show_detail(entry)
            else:
                self.show_library()

        def save(_event) -> None:
            left, top, right, bottom = self._selection
            dw, dh = self._crop_dims
            if right - left < 6 or bottom - top < 6:
                self._error("المنطقة المحددة صغيرة جداً، اسحب لتحديد منطقة أكبر.")
                return
            box = (left / dw, top / dh, right / dw, bottom / dh)
            try:
                self.library.make_thumbnail(entry, box)
            except Exception as exc:
                self._error(f"تعذر إنشاء المصغرة: {exc}")
                return

            if self.return_to_detail:
                self.show_detail(entry)
            else:
                self.show_library()
            self._toast("تم حفظ الصورة المصغرة")

        self.root.content = self._page_shell(
            self._back_row(
                "قص الصورة المصغرة",
                back,
                [
                    ft.Text(
                        "اسحب على الصورة لتحديد المنطقة",
                        size=12,
                        color=MUTED,
                    )
                ],
            ),
            ft.Container(
                alignment=ft.Alignment.CENTER,
                content=gesture,
            ),
            ft.Row(
                [
                    self.selection_label,
                    ft.Container(expand=True),
                    ft.TextButton(
                        "تحديد الكل",
                        icon=ft.Icons.SELECT_ALL,
                        on_click=self._select_all,
                    ),
                    ft.TextButton(
                        "مربع",
                        icon=ft.Icons.CROP_SQUARE,
                        on_click=self._select_square,
                    ),
                ]
            ),
            ft.Row(
                [
                    ft.Container(expand=True),
                    ft.OutlinedButton(
                        "تخطي",
                        on_click=back,
                        style=self._outline_style(),
                    ),
                    ft.FilledButton(
                        "حفظ المصغرة",
                        icon=ft.Icons.SAVE,
                        on_click=save,
                        style=self._button_style(),
                    ),
                ],
                spacing=10,
            ),
        )

        self._update_selection(0, 0, display_width, display_height, refresh=False)
        self.page.update()

        if flash:
            self._toast(flash)

    # -- أحداث السحب ------------------------------------------------------

    def _clamp(self, value: float, upper: int) -> float:
        return max(0.0, min(float(value), float(upper)))

    def _crop_pan_start(self, event: ft.DragStartEvent) -> None:
        width, height = self._crop_dims
        position = event.local_position
        self._crop_start = (
            self._clamp(position.x, width),
            self._clamp(position.y, height),
        )
        x, y = self._crop_start
        self._update_selection(x, y, x, y)

    def _crop_pan_update(self, event: ft.DragUpdateEvent) -> None:
        width, height = self._crop_dims
        x = self._clamp(event.local_position.x, width)
        y = self._clamp(event.local_position.y, height)
        start_x, start_y = self._crop_start
        self._update_selection(
            min(start_x, x),
            min(start_y, y),
            max(start_x, x),
            max(start_y, y),
        )

    def _update_selection(
        self, left: float, top: float, right: float, bottom: float, refresh: bool = True
    ) -> None:
        if self.crop_rect is None or self.selection_label is None:
            return
        self._selection = [left, top, right, bottom]
        self.crop_rect.left = left
        self.crop_rect.top = top
        self.crop_rect.width = max(1.0, right - left)
        self.crop_rect.height = max(1.0, bottom - top)

        display_width, display_height = self._crop_dims
        source_width, source_height = self._crop_source
        source_w = round((right - left) * source_width / display_width)
        source_h = round((bottom - top) * source_height / display_height)
        self.selection_label.value = f"المحدد: {source_w} × {source_h} بكسل"

        if refresh:
            self.crop_rect.update()
            self.selection_label.update()

    def _select_all(self, _event) -> None:
        width, height = self._crop_dims
        self._update_selection(0, 0, width, height)

    def _select_square(self, _event) -> None:
        width, height = self._crop_dims
        side = min(width, height)
        left = (width - side) / 2
        top = (height - side) / 2
        self._update_selection(left, top, left + side, top + side)


# ---------------------------------------------------------------------------
