"""تكبير وتحريك صورة داخل نافذة: رياضيات واحدة للقص وللتفاصيل.

الصورة تُعرض بحجم ``_fit_size`` عند 1x، والتكبير يضرب ذلك الحجم، والإزاحة
بالبكسل من أعلى يسار النافذة. عند التكبير تبقى الصورة مغطّية للنافذة، فلا
فراغ يظهر عند السحب، والتصغير إلى 1x يعيد الإزاحة إلى الصفر.

ما يعرفه هذا الملف: الهندسة والتقييد والتكبير حول نقطة. وما لا يعرفه: الإطار
والمقابض (في شاشة القص) وأزرار الشاشة (في كل شاشة). من يستعمله يضع
``_zoom_redraw`` ويسمّي نقطة ارتكازه عند كل تكبير.
"""

from __future__ import annotations

from collections.abc import Callable


def scroll_delta_y(event) -> float:
    """حركة العجلة رأسياً من حدث تمرير حقيقي: سالبة للأعلى، موجبة للأسفل.

    flet يسلّم ``ScrollEvent`` فيه ``scroll_delta`` من نوع Offset. الأسماء
    ``scroll_delta_y`` و``local_x`` ليست على الحدث إطلاقاً، فمن قرأها رجع من
    أول سطر في كل عجلة: التكبير لا يحدث، واختبار على شكل مخترع يمرّ.
    """
    delta = getattr(event, "scroll_delta", None)
    value = getattr(delta, "y", 0.0)
    return float(value or 0.0)


def scroll_position(event) -> tuple[float, float] | None:
    """موضع المؤشر داخل نافذة الصورة عند التمرير، أو None إن لم يصل موضع."""
    point = getattr(event, "local_position", None)
    x = getattr(point, "x", None)
    y = getattr(point, "y", None)
    if x is None or y is None:
        return None
    return (float(x), float(y))


def fit_inside(
    natural: tuple[int, int], area: tuple[int, int]
) -> tuple[int, int]:
    """أكبر حجم للصورة داخل مساحة، بلا تكبير فوق بكسل الصورة.

    شاشتان تحسبان هذا الحجم: التفاصيل لنافذة العرض، والقص لحدود الإطار. كانت
    الصيغة مكتوبة في كل واحدة، فأي تعديل في واحدة كان يجعل الصورة تُقاس
    بمقاسين في شاشتين من البرنامج نفسه.
    """
    width, height = natural
    if width <= 0 or height <= 0:
        # صورة تالفة أو غير موجودة: المساحة تبقى، والرسالة من المعاينة
        return (area[0], area[1])
    scale = min(area[0] / width, area[1] / height, 1.0)
    return (max(1, round(width * scale)), max(1, round(height * scale)))


class ZoomPane:
    """حالة التكبير والإزاحة، مشتركة بين شاشة القص وشاشة التفاصيل."""

    ZOOM_MAX = 6.0

    _zoom: float = 1.0
    _offset: list[float] = [0.0, 0.0]
    _fit_size: tuple[int, int] = (1, 1)
    _viewport: tuple[int, int] = (1, 1)
    # كل شاشة تضع دالة رسمها هنا. اسم الطريقة لا يكفي: الشاشتان تعيشان في
    # الصنف نفسه، فطريقة واحدة باسم واحد كانت ستُحلّ لشاشة واحدة منهما.
    _zoom_redraw: Callable[[], None] | None = None

    # -- حالة --------------------------------------------------------------

    def _reset_zoom(self, fit_size: tuple[int, int], viewport: tuple[int, int]) -> None:
        """يبدأ كل شيء عند 1x وفي وسط النافذة: صورة جديدة تبدأ من الحجم الكامل."""
        self._fit_size = (int(fit_size[0]), int(fit_size[1]))
        self._viewport = (int(viewport[0]), int(viewport[1]))
        self._zoom = 1.0
        self._offset = self._centred_offset()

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
        """الصورة لا تُسحب خارج النافذة: تغطيها إن كانت أكبر، وتبقى داخلها إن كانت أصغر."""
        view_width, view_height = self._viewport
        width, height = self._image_screen_size()
        x, y = self._offset[0], self._offset[1]
        if width <= view_width:
            # أصغر من النافذة: مداها كله بلا فراغ. الوسط نقطة البداية، لا المكان
            # الوحيد: التكبير حول المؤشر يبقى صادقاً والصورة أصغر من الإطار.
            x = min(max(0.0, x), view_width - width)
        else:
            x = max(view_width - width, min(0.0, x))
        if height <= view_height:
            y = min(max(0.0, y), view_height - height)
        else:
            y = max(view_height - height, min(0.0, y))
        self._offset = [x, y]

    def _centred_offset(self) -> list[float]:
        """موضع الصورة في وسط النافذة، وهو ما يبدأ منه 1x."""
        view_width, view_height = self._viewport
        width, height = self._image_screen_size()
        return [(view_width - width) / 2, (view_height - height) / 2]

    def _pan_to(self, offset_x: float, offset_y: float) -> None:
        """إزاحة مطلقة: كل سحب يحسبها من نقطة بدايته، فلا يتراكم خطأ التقييد."""
        self._offset = [offset_x, offset_y]
        self._clamp_offset()
        self._redraw()

    # -- التكبير -----------------------------------------------------------

    def _zoom_to(self, zoom: float, anchor: tuple[float, float] | None = None) -> None:
        """يكبّر مثبتاً نقطة الارتكاز في مكانها على الشاشة، لا مركز النافذة.

        ``anchor`` نقطة بإحداثيات الصورة (0..1): شاشة القص تعطي مركز إطارها،
        وشاشة التفاصيل تعطي ما تحت المؤشر.
        """
        zoom = max(1.0, min(self.ZOOM_MAX, zoom))
        anchor_x_ratio, anchor_y_ratio = anchor if anchor is not None else (0.5, 0.5)
        anchor_x, anchor_y = self._screen_point(anchor_x_ratio, anchor_y_ratio)
        self._zoom = zoom
        width, height = self._image_screen_size()
        self._offset = [
            anchor_x - anchor_x_ratio * width,
            anchor_y - anchor_y_ratio * height,
        ]
        self._clamp_offset()
        self._redraw()

    def _zoom_by(self, factor: float, anchor: tuple[float, float] | None = None) -> None:
        self._zoom_to(self._zoom * factor, anchor)

    def _wheel_zoom(
        self,
        event,
        fallback_anchor: tuple[float, float],
        remember: Callable[[tuple[float, float]], None] | None = None,
    ) -> None:
        """عجلة الفأرة: خطوة واحدة حول ما تحت المؤشر، أو حول نقطة بديلة.

        الشاشتان تفعلان الشيء نفسه بنفس المعامل (1.15): نسختان منه كانتا
        تفترقان عند أول تعديل، فيصير التكبير في شاشة أسرع من الأخرى بلا سبب.
        ``remember`` يحفظ موضع المؤشر عند الشاشة التي تحتاجه.
        """
        delta = scroll_delta_y(event)
        if not delta:
            return
        point = scroll_position(event)
        if point is not None and remember is not None:
            remember(point)
        anchor = self._image_point(*point) if point is not None else fallback_anchor
        self._zoom_by(1.15 if delta < 0 else 1 / 1.15, anchor)

    def _reset_zoom_view(self) -> None:
        """«ملء»: 1x في وسط النافذة."""
        self._zoom = 1.0
        self._offset = self._centred_offset()
        self._redraw()

    # -- ما ينفّذه المستعمل ------------------------------------------------

    def _redraw(self) -> None:
        """يرسم ما تغيّر. شاشة تستعمل الصنف ولم تضع ``_zoom_redraw`` خطأ برمجي."""
        redraw = self._zoom_redraw
        if redraw is None:
            raise NotImplementedError("الشاشة التي تستعمل ZoomPane تضع _zoom_redraw")
        redraw()
