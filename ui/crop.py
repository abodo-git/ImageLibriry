"""شاشة القص: السحب، التحديد، والحفظ."""

from __future__ import annotations

import flet as ft
from PIL import Image

from core import (
    Entry,
    adjusted_picture,
    open_photo,
    progress_count,
)
from ui.base import ScreenBase, failure_text
from ui.theme import (
    ACCENT,
    CROP_MAX_WIDTH,
    MUTED,
)


class CropScreen(ScreenBase):
    """شاشة القص: السحب، التحديد، والحفظ."""

    # نسبة العرض إلى الارتفاع المختارة، أو None للقص الحر
    _aspect: float | None = None
    _aspect_name: str = "حر"

    # ارتفاع الصفوف الثابتة حول المعاينة: العنوان، شريط التسوية، سطر التحديد
    # والنسب، صف الأدوات، وصف الأزرار المثبّت في الأسفل. المعاينة تأخذ ما بقي
    # من النافذة، فلا يمكن أن يدفع صف جديد أزرار الحفظ خارجها.
    CROP_RESERVED_HEIGHT = 420
    CROP_MIN_PREVIEW = 120

    def show_crop(self, entry: Entry, return_to_detail: bool, flash: str | None = None) -> None:
        self.current = entry
        self.return_to_detail = return_to_detail
        self._aspect = None
        self._aspect_name = "حر"

        preview = self.library.preview_path(entry)
        with Image.open(preview) as image:
            preview_width, preview_height = image.size
        with open_photo(entry.path) as handle, Image.open(handle) as image:
            # نفس التحويل الذي تستخدمه المصغرة والتصدير، فالإحداثيات متطابقة
            source = adjusted_picture(image, entry.rotate, entry.angle)
            self._crop_source = source.size

        # نترك هامشاً للعنوان والأزرار حتى تظل الصورة كاملة داخل النافذة
        page_width = getattr(self.page, "width", None) or 1200
        page_height = getattr(self.page, "height", None) or 850
        max_width = min(CROP_MAX_WIDTH, max(320, page_width - 100))
        max_height = min(520, max(self.CROP_MIN_PREVIEW, page_height - self.CROP_RESERVED_HEIGHT))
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
            if self.crop_queue and not self.return_to_detail:
                # في قص مجموعة نتجاوز هذه الصورة بدل الخروج من الشاشة
                self._advance_crop_queue()
                return
            if self.return_to_detail:
                self.show_detail(entry)
            else:
                self.show_library()

        def save(_event) -> None:
            if not self._save_crop(entry):
                return
            if self.crop_queue and not self.return_to_detail:
                self._advance_crop_queue()
                return
            if self.return_to_detail:
                self.show_detail(entry)
            else:
                self.show_library()
            self._toast("تم حفظ الصورة المصغرة")

        # في قص مجموعة: يقول الشريط أي صورة من كم، فمن يقصّ عشرين لا يعدّها
        # من ذاكرته. والعدد وحده بلا اسم معدود بجانبه.
        position: list[ft.Control] = []
        if self.crop_queue and getattr(self, "crop_total", 0):
            done = self.crop_total - len(self.crop_queue)
            position = [
                ft.Text(
                    f"المجموعة: {progress_count(done, self.crop_total)}",
                    size=12,
                    color=MUTED,
                )
            ]

        self.root.content = self._page_shell(
            self._back_row(
                "قص الصورة المصغرة",
                back,
                [
                    ft.Text(
                        "اسحب على الصورة لتحديد المنطقة",
                        size=12,
                        color=MUTED,
                    ),
                    *position,
                ],
            ),
            ft.Container(
                alignment=ft.Alignment.CENTER,
                content=gesture,
            ),
            ft.Row(
                [
                    ft.Text("التسوية:", size=12, color=MUTED),
                    ft.Slider(
                        min=-15,
                        max=15,
                        divisions=60,
                        value=max(-15.0, min(15.0, entry.angle)),
                        label="{value}°",
                        expand=True,
                        on_change_end=lambda event: self._straighten(
                            entry, float(event.control.value)
                        ),
                    ),
                    ft.Text(f"{entry.angle:.1f}°", size=12, color=MUTED),
                    ft.TextButton(
                        "تصفير",
                        tooltip="إرجاع الزاوية إلى الصفر",
                        on_click=lambda _event: self._straighten(entry, 0.0),
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(
                [
                    self.selection_label,
                    ft.Container(expand=True),
                    ft.Text("النسبة:", size=12, color=MUTED),
                ],
                spacing=8,
            ),
            # صف النسب بلا عنصر يتمدد: عنصر متمدد داخل صف يلتف كان يمدّ الصف
            # إلى ارتفاع الفراغ المتبقي ويظهر كتلة رمادية تحجب ما تحته.
            ft.Row(
                [
                    ft.TextButton(
                        name,
                        on_click=lambda _event, value=aspect, label=name: self._set_aspect(
                            value, label
                        ),
                    )
                    for name, aspect in (
                        ("حر", None),
                        ("1:1", 1.0),
                        ("4:3", 4 / 3),
                        ("3:2", 3 / 2),
                        ("16:9", 16 / 9),
                        ("9:16", 9 / 16),
                    )
                ],
                wrap=True,
                spacing=4,
            ),
            ft.Row(
                [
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
                    ft.TextButton(
                        "تدوير يمين",
                        icon=ft.Icons.ROTATE_RIGHT,
                        on_click=lambda _event: self._rotate(entry, 1),
                    ),
                    ft.TextButton(
                        "تدوير يسار",
                        icon=ft.Icons.ROTATE_LEFT,
                        on_click=lambda _event: self._rotate(entry, -1),
                    ),
                ]
            ),
            footer=ft.Row(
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
                        autofocus=True,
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
        left, top, right, bottom = self._apply_aspect(left, top, right, bottom)
        self._selection = [left, top, right, bottom]
        self.crop_rect.left = left
        self.crop_rect.top = top
        self.crop_rect.width = max(1.0, right - left)
        self.crop_rect.height = max(1.0, bottom - top)

        display_width, display_height = self._crop_dims
        source_width, source_height = self._crop_source
        source_w = round((right - left) * source_width / display_width)
        source_h = round((bottom - top) * source_height / display_height)
        ratio = "" if self._aspect is None else f" · نسبة {self._aspect_name}"
        self.selection_label.value = f"المحدد: {source_w} × {source_h} بكسل{ratio}"

        if refresh:
            self.crop_rect.update()
            self.selection_label.update()

    def _save_crop(self, entry: Entry) -> bool:
        """يحفظ التحديد الحالي، ويعيد False إذا لم يصلح."""
        left, top, right, bottom = self._selection
        dw, dh = self._crop_dims
        if right - left < 6 or bottom - top < 6:
            self._error("المنطقة المحددة صغيرة جداً، اسحب لتحديد منطقة أكبر.")
            return False
        box = (left / dw, top / dh, right / dw, bottom / dh)
        try:
            self.library.make_thumbnail(entry, box)
        except Exception as exc:
            self._error(failure_text("إنشاء المصغرة", exc, entry.name))
            return False
        return True

    def _straighten(self, entry: Entry, angle: float) -> None:
        """يسوّي الأفق بزاوية صغيرة، ويعيد الشاشة على النتيجة.

        القص القديم يخص زاوية أخرى، فيُعاد التحديد كاملاً كما في التدوير.
        """
        try:
            self.library.set_angle(entry, angle)
        except Exception as exc:
            self._error(failure_text("تسوية الصورة", exc, entry.name))
            return
        self.show_crop(entry, return_to_detail=self.return_to_detail)

    def _rotate(self, entry: Entry, steps: int) -> None:
        """يدوّر ربع دورة ويعيد الشاشة على الصورة في اتجاهها الجديد.

        القص القديم يخص الاتجاه القديم، فيُعاد التحديد كاملاً بدل أن يُطبَّق على
        صورة مدوّرة بإحداثيات قديمة.
        """
        try:
            self.library.rotate_entry(entry, steps)
        except Exception as exc:
            self._error(failure_text("تدوير الصورة", exc, entry.name))
            return
        self.show_crop(entry, return_to_detail=self.return_to_detail)

    def _apply_aspect(
        self, left: float, top: float, right: float, bottom: float
    ) -> tuple[float, float, float, float]:
        """يضبط التحديد على النسبة المختارة، مثبتاً طرفه الأعلى الأيسر.

        التثبيت عند السحب يجعل الاختيار متوقعاً: ما تسحبه هو ما تحصل عليه.
        """
        if self._aspect is None:
            return left, top, right, bottom
        width, height = self._crop_dims
        box_width = max(1.0, right - left)
        box_height = box_width / self._aspect
        if box_height > height:
            box_height = height
            box_width = box_height * self._aspect
        right = min(float(width), left + box_width)
        bottom = min(float(height), top + box_height)
        box_width = right - left
        box_height = bottom - top
        if box_height <= 0:
            return left, top, right, bottom
        if abs(box_width / box_height - self._aspect) > 1e-6:
            box_width = box_height * self._aspect
            right = min(float(width), left + box_width)
        return left, top, right, bottom

    def _set_aspect(self, aspect: float | None, name: str) -> None:
        """يختار نسبة، ويعيد توسيط التحديد الحالي عليها."""
        self._aspect = aspect
        self._aspect_name = name
        left, top, right, bottom = self._selection
        if aspect is None:
            self._update_selection(left, top, right, bottom)
            return
        width, height = self._crop_dims
        centre_x = (left + right) / 2
        centre_y = (top + bottom) / 2
        box_width = max(1.0, right - left)
        box_height = box_width / aspect
        if box_height > height:
            box_height = height
            box_width = box_height * aspect
        box_width = min(box_width, float(width))
        box_height = min(box_height, float(height))
        new_left = min(max(0.0, centre_x - box_width / 2), width - box_width)
        new_top = min(max(0.0, centre_y - box_height / 2), height - box_height)
        self._update_selection(new_left, new_top, new_left + box_width, new_top + box_height)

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
