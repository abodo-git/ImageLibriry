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

    # مقبض بحجم ثابت على الشاشة، ومنطقة التقاط أوسع منه قليلاً حتى يُمسك
    # بالماوس بلا دقة، وأصغر إطار مسموح بالبكسل على الشاشة.
    HANDLE = 14
    GRAB = 10
    MIN_BOX_PX = 24
    ZOOM_MAX = 6.0

    # قيم ابتدائية قبل فتح الشاشة: من ينادي الحفظ بلا شاشة يحصل على رسالة
    # "المنطقة صغيرة جداً"، لا على انهيار بلا اسم.
    _zoom: float = 1.0
    _box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    _offset: list[float] = [0.0, 0.0]
    _fit_size: tuple[int, int] = (1, 1)
    _viewport: tuple[int, int] = (1, 1)
    _crop_source: tuple[int, int] = (0, 0)
    _crop_dims: tuple[int, int] = (1, 1)
    _mode: str = "none"
    _edge: str = ""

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

        # الإطار يُحفظ بإحداثيات الصورة (0..1)، لا بإحداثيات الشاشة: التكبير
        # يغيّر حجم الصورة على الشاشة ولا يجوز أن يغيّر ما سيُقص.
        self._fit_size = (display_width, display_height)
        self._viewport = (display_width, display_height)
        self._zoom = 1.0
        self._offset = [0.0, 0.0]
        self._box = (0.0, 0.0, 1.0, 1.0)
        self._mode = "none"
        self._edge = ""
        self._start_pointer = (0.0, 0.0)
        self._start_box = self._box
        self._start_offset = (0.0, 0.0)

        self.crop_image = ft.Image(src=str(preview), fit=ft.BoxFit.FILL)
        self.crop_rect = ft.Container(
            border=ft.Border.all(2, ACCENT),
            bgcolor=ft.Colors.with_opacity(0.14, ACCENT),
            border_radius=2,
        )
        # المقابض بحجم ثابت بالبكسل على الشاشة: داخل شجرة مكبَّرة كانت ستكبر
        # مع التكبير، فتصير 56 بكسل عند 4x ولا تُمسك عند 1x.
        self.handles = {
            edge: ft.Container(
                width=self.HANDLE,
                height=self.HANDLE,
                bgcolor=ACCENT,
                border_radius=3,
            )
            for edge in ("nw", "n", "ne", "e", "se", "s", "sw", "w")
        }
        self.selection_label = ft.Text("", size=12, color=MUTED)
        self.crop_hint = ft.Text("", size=11, color=MUTED)

        stack = ft.Stack(
            [self.crop_image, self.crop_rect, *self.handles.values()],
            width=display_width,
            height=display_height,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )

        gesture = ft.GestureDetector(
            content=stack,
            drag_interval=16,
            on_pan_start=self._crop_pan_start,
            on_pan_update=self._crop_pan_update,
            on_pan_end=self._crop_pan_end,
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
                    ft.Text("اسحب داخل الإطار لتحريكه، ومن مقبض لتغيير حجمه", size=12, color=MUTED),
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
                    ft.TextButton(
                        "تصغير",
                        icon=ft.Icons.ZOOM_OUT,
                        tooltip="تصغير الصورة داخل الإطار",
                        on_click=lambda _event: self._zoom_by(1 / 1.25),
                    ),
                    ft.TextButton(
                        "تكبير",
                        icon=ft.Icons.ZOOM_IN,
                        tooltip="تكبير الصورة داخل الإطار",
                        on_click=lambda _event: self._zoom_by(1.25),
                    ),
                    ft.TextButton(
                        "ملء",
                        icon=ft.Icons.FIT_SCREEN,
                        tooltip="إرجاع الصورة إلى حجم النافذة",
                        on_click=lambda _event: self._zoom_to(1.0),
                    ),
                ],
                spacing=4,
            ),
            ft.Row([self.crop_hint], spacing=4),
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

        self._draw(refresh=False)
        self.page.update()

        if flash:
            self._toast(flash)

    # -- الهندسة: إحداثيات الصورة والشاشة ---------------------------------

    def _image_screen_size(self) -> tuple[float, float]:
        """حجم الصورة على الشاشة عند التكبير الحالي."""
        width, height = self._fit_size
        return (width * self._zoom, height * self._zoom)

    def _screen_point(self, nx: float, ny: float) -> tuple[float, float]:
        """نقطة بإحداثيات الصورة (0..1) إلى بكسل على الشاشة."""
        width, height = self._image_screen_size()
        return (self._offset[0] + nx * width, self._offset[1] + ny * height)

    def _image_point(self, px: float, py: float) -> tuple[float, float]:
        """بكسل على الشاشة إلى إحداثيات الصورة (0..1)، مقصوصة على الصورة."""
        width, height = self._image_screen_size()
        nx = (px - self._offset[0]) / width if width else 0.0
        ny = (py - self._offset[1]) / height if height else 0.0
        return (max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))

    def _clamp_offset(self) -> None:
        """الصورة تغطي النافذة عند التكبير، ولا تُسحب خارجها."""
        view_width, view_height = self._viewport
        width, height = self._image_screen_size()
        x, y = self._offset[0], self._offset[1]
        x = 0.0 if width <= view_width else max(view_width - width, min(0.0, x))
        y = 0.0 if height <= view_height else max(view_height - height, min(0.0, y))
        self._offset = [x, y]

    # -- الرسم -------------------------------------------------------------

    def _draw(self, refresh: bool = True) -> None:
        """يرسم الصورة والإطار والمقابض من الحالة: تكبير، إزاحة، وإطار."""
        width, height = self._image_screen_size()
        self.crop_image.width = width
        self.crop_image.height = height
        self.crop_image.left = self._offset[0]
        self.crop_image.top = self._offset[1]

        left, top = self._screen_point(self._box[0], self._box[1])
        right, bottom = self._screen_point(self._box[2], self._box[3])
        self.crop_rect.left = left
        self.crop_rect.top = top
        self.crop_rect.width = max(1.0, right - left)
        self.crop_rect.height = max(1.0, bottom - top)

        for edge, handle in self.handles.items():
            x = {"nw": left, "w": left, "sw": left}.get(edge)
            if x is None:
                x = {"ne": right, "e": right, "se": right}.get(edge)
            if x is None:
                x = (left + right) / 2
            y = {"nw": top, "n": top, "ne": top}.get(edge)
            if y is None:
                y = {"sw": bottom, "s": bottom, "se": bottom}.get(edge)
            if y is None:
                y = (top + bottom) / 2
            handle.left = x - self.HANDLE / 2
            handle.top = y - self.HANDLE / 2

        source_width, source_height = self._crop_source
        crop_w = round((self._box[2] - self._box[0]) * source_width)
        crop_h = round((self._box[3] - self._box[1]) * source_height)
        ratio = "" if self._aspect is None else f" · نسبة {self._aspect_name}"
        self.selection_label.value = f"المحدد: {crop_w} × {crop_h} بكسل{ratio}"
        self.crop_hint.value = self._hint_text()

        if refresh:
            for control in (
                self.crop_image,
                self.crop_rect,
                self.selection_label,
                self.crop_hint,
                *self.handles.values(),
            ):
                control.update()

    def _hint_text(self) -> str:
        """يقول أي سحب يفعل ماذا الآن، لأن المعنى يتغيّر مع التكبير."""
        if self._zoom > 1.0:
            return (
                "داخل الإطار: تحريكه · المقابض: تغيير حجمه ·"
                " خارجه: تحريك الصورة المكبّرة"
            )
        return "داخل الإطار: تحريكه · المقابض: تغيير حجمه · خارجه: تحديد منطقة جديدة"

    # -- السحب -------------------------------------------------------------

    def _zone_at(self, px: float, py: float) -> tuple[str, str]:
        """ماذا يعني السحب من هذه النقطة؟ يُقرَّر عند الضغط لا في أثنائه.

        سحب واحد لا يخدم غرضين: لو تحرّك الإطار والصورة معاً لبدا البرنامج
        مكسوراً عند أول سحب قرب الطرف.
        """
        left, top = self._screen_point(self._box[0], self._box[1])
        right, bottom = self._screen_point(self._box[2], self._box[3])
        near_left = abs(px - left) <= self.GRAB
        near_right = abs(px - right) <= self.GRAB
        near_top = abs(py - top) <= self.GRAB
        near_bottom = abs(py - bottom) <= self.GRAB
        across_x = left - self.GRAB <= px <= right + self.GRAB
        across_y = top - self.GRAB <= py <= bottom + self.GRAB

        vertical = "n" if near_top else ("s" if near_bottom else "")
        horizontal = "w" if near_left else ("e" if near_right else "")
        if vertical and horizontal and across_x and across_y:
            return ("resize", vertical + horizontal)
        if vertical and across_x:
            return ("resize", vertical)
        if horizontal and across_y:
            return ("resize", horizontal)
        if left <= px <= right and top <= py <= bottom:
            return ("move", "")
        if self._zoom > 1.0:
            return ("pan", "")
        return ("draw", "")

    def _crop_pan_start(self, event: ft.DragStartEvent) -> None:
        position = event.local_position
        self._start_pointer = (position.x, position.y)
        self._start_box = self._box
        self._start_offset = (self._offset[0], self._offset[1])
        self._mode, self._edge = self._zone_at(position.x, position.y)
        if self._mode == "draw":
            nx, ny = self._image_point(position.x, position.y)
            self._box = (nx, ny, nx, ny)
            self._draw()

    def _crop_pan_update(self, event: ft.DragUpdateEvent) -> None:
        position = event.local_position
        if self._mode == "pan":
            self._offset[0] = self._start_offset[0] + (position.x - self._start_pointer[0])
            self._offset[1] = self._start_offset[1] + (position.y - self._start_pointer[1])
            self._clamp_offset()
            self._draw()
            return
        if self._mode == "move":
            anchor = self._image_point(*self._start_pointer)
            here = self._image_point(position.x, position.y)
            dx, dy = here[0] - anchor[0], here[1] - anchor[1]
            left, top, right, bottom = self._start_box
            width, height = right - left, bottom - top
            left = min(max(0.0, left + dx), 1.0 - width)
            top = min(max(0.0, top + dy), 1.0 - height)
            self._box = self._fit_aspect((left, top, left + width, top + height))
            self._draw()
            return
        if self._mode == "resize":
            nx, ny = self._image_point(position.x, position.y)
            self._box = self._fit_aspect(self._resized(self._start_box, self._edge, nx, ny))
            self._draw()
            return
        if self._mode == "draw":
            anchor = self._image_point(*self._start_pointer)
            here = self._image_point(position.x, position.y)
            left, right = sorted((anchor[0], here[0]))
            top, bottom = sorted((anchor[1], here[1]))
            self._box = self._fit_aspect((left, top, right, bottom))
            self._draw()

    def _crop_pan_end(self, _event) -> None:
        self._mode = "none"
        self._edge = ""

    def _resized(
        self, box: tuple[float, float, float, float], edge: str, nx: float, ny: float
    ) -> tuple[float, float, float, float]:
        """يحرّك الطرف المسحوب ويترك الطرف المقابل مثبتاً في مكانه."""
        left, top, right, bottom = box
        min_x = self.MIN_BOX_PX / max(1.0, self._image_screen_size()[0])
        min_y = self.MIN_BOX_PX / max(1.0, self._image_screen_size()[1])
        if "w" in edge:
            left = min(nx, right - min_x)
        if "e" in edge:
            right = max(nx, left + min_x)
        if "n" in edge:
            top = min(ny, bottom - min_y)
        if "s" in edge:
            bottom = max(ny, top + min_y)
        left = max(0.0, min(1.0, left))
        top = max(0.0, min(1.0, top))
        right = max(0.0, min(1.0, right))
        bottom = max(0.0, min(1.0, bottom))
        return (left, top, right, bottom)

    def _fit_aspect(
        self, box: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        """يضبط الإطار على النسبة المختارة، مثبتاً طرفه الأعلى الأيسر.

        النسبة تُحسب ببكسل الصورة الأصلية، لا ببكسل الشاشة: التكبير يغيّر
        الثانية ولا يغيّر ما سيُقص.
        """
        if self._aspect is None:
            return box
        left, top, right, bottom = box
        source_width, source_height = self._crop_source
        width = max(1.0, (right - left) * source_width)
        height = width / self._aspect
        if height > source_height:
            height = float(source_height)
            width = height * self._aspect
        new_right = left + width / source_width
        new_bottom = top + height / source_height
        if new_right > 1.0:
            new_right = 1.0
            new_bottom = top + (new_right - left) * source_width / self._aspect / source_height
        if new_bottom > 1.0:
            new_bottom = 1.0
            new_right = left + (new_bottom - top) * source_height * self._aspect / source_width
        return (left, top, max(new_right, left), max(new_bottom, top))

    # -- التكبير -----------------------------------------------------------

    def _zoom_to(self, zoom: float) -> None:
        """يكبّر مثبتاً مركز الإطار في مكانه على الشاشة، لا مركز النافذة."""
        zoom = max(1.0, min(self.ZOOM_MAX, zoom))
        centre_x = (self._box[0] + self._box[2]) / 2
        centre_y = (self._box[1] + self._box[3]) / 2
        anchor_x, anchor_y = self._screen_point(centre_x, centre_y)
        self._zoom = zoom
        width, height = self._image_screen_size()
        self._offset[0] = anchor_x - centre_x * width
        self._offset[1] = anchor_y - centre_y * height
        self._clamp_offset()
        self._draw()

    def _zoom_by(self, factor: float) -> None:
        self._zoom_to(self._zoom * factor)

    # -- الحفظ -------------------------------------------------------------

    def _save_crop(self, entry: Entry) -> bool:
        """يحفظ التحديد الحالي بإحداثيات الصورة، ويعيد False إذا لم يصلح."""
        left, top, right, bottom = self._box
        source_width, source_height = self._crop_source
        if (right - left) * source_width < 6 or (bottom - top) * source_height < 6:
            self._error("المنطقة المحددة صغيرة جداً، اسحب لتحديد منطقة أكبر.")
            return False
        try:
            self.library.make_thumbnail(entry, (left, top, right, bottom))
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

    def _set_aspect(self, aspect: float | None, name: str) -> None:
        """يختار نسبة، ويعيد توسيط الإطار الحالي عليها."""
        self._aspect = aspect
        self._aspect_name = name
        left, top, right, bottom = self._box
        centre_x = (left + right) / 2
        centre_y = (top + bottom) / 2
        if aspect is None:
            self._draw()
            return
        source_width, source_height = self._crop_source
        width = max(1.0, (right - left) * source_width)
        height = width / aspect
        if height > source_height:
            height = float(source_height)
            width = height * aspect
        half_w = width / source_width / 2
        half_h = height / source_height / 2
        new_left = min(max(0.0, centre_x - half_w), 1.0 - 2 * half_w)
        new_top = min(max(0.0, centre_y - half_h), 1.0 - 2 * half_h)
        self._box = (new_left, new_top, new_left + 2 * half_w, new_top + 2 * half_h)
        self._draw()

    def _select_all(self, _event) -> None:
        self._box = self._fit_aspect((0.0, 0.0, 1.0, 1.0))
        self._draw()

    def _select_square(self, _event) -> None:
        """أكبر مربع داخل الصورة، بالبكسل الأصلي لا بالبكسل المعروض."""
        source_width, source_height = self._crop_source
        side = min(source_width, source_height)
        width = side / source_width
        height = side / source_height
        left = (1.0 - width) / 2
        top = (1.0 - height) / 2
        self._box = self._fit_aspect((left, top, left + width, top + height))
        self._draw()


# ---------------------------------------------------------------------------
