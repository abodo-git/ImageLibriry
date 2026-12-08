"""تكبير وتحريك صورة داخل نافذة: رياضيات واحدة للقص وللتفاصيل.

الصورة تُعرض بحجم ``_fit_size`` عند 1x، والتكبير يضرب ذلك الحجم، والإزاحة
بالبكسل من أعلى يسار النافذة. عند التكبير تبقى الصورة مغطّية للنافذة، فلا
فراغ يظهر عند السحب، والتصغير إلى 1x يعيد الإزاحة إلى الصفر.

ما يعرفه هذا الملف: الهندسة والتقييد والتكبير حول نقطة. وما لا يعرفه: الإطار
والمقابض (في شاشة القص) وأزرار الشاشة (في كل شاشة). من يستعمله ينفّذ
``_redraw`` و``_zoom_anchor``.
"""

from __future__ import annotations


class ZoomPane:
    """حالة التكبير والإزاحة، مشتركة بين شاشة القص وشاشة التفاصيل."""

    ZOOM_MAX = 6.0

    _zoom: float = 1.0
    _offset: list[float] = [0.0, 0.0]
    _fit_size: tuple[int, int] = (1, 1)
    _viewport: tuple[int, int] = (1, 1)

    # -- حالة --------------------------------------------------------------

    def _reset_zoom(self, fit_size: tuple[int, int], viewport: tuple[int, int]) -> None:
        """يبدأ كل شيء عند 1x وبلا إزاحة: صورة جديدة تبدأ من الحجم الكامل."""
        self._fit_size = (int(fit_size[0]), int(fit_size[1]))
        self._viewport = (int(viewport[0]), int(viewport[1]))
        self._zoom = 1.0
        self._offset = [0.0, 0.0]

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

    def _pan_by(self, dx: float, dy: float) -> None:
        self._offset = [self._offset[0] + dx, self._offset[1] + dy]
        self._clamp_offset()
        self._redraw()

    # -- التكبير -----------------------------------------------------------

    def _zoom_anchor(self) -> tuple[float, float]:
        """النقطة التي يثبتها التكبير. من له إطار يثبت مركزه، ومن له مؤشر يثبته."""
        return (0.5, 0.5)

    def _zoom_to(self, zoom: float) -> None:
        """يكبّر مثبتاً نقطة الارتكاز في مكانها على الشاشة، لا مركز النافذة."""
        zoom = max(1.0, min(self.ZOOM_MAX, zoom))
        anchor_x_ratio, anchor_y_ratio = self._zoom_anchor()
        anchor_x, anchor_y = self._screen_point(anchor_x_ratio, anchor_y_ratio)
        self._zoom = zoom
        width, height = self._image_screen_size()
        self._offset = [
            anchor_x - anchor_x_ratio * width,
            anchor_y - anchor_y_ratio * height,
        ]
        self._clamp_offset()
        self._redraw()

    def _zoom_by(self, factor: float) -> None:
        self._zoom_to(self._zoom * factor)

    def _reset_zoom_view(self) -> None:
        """«ملء»: 1x بلا إزاحة."""
        self._zoom = 1.0
        self._offset = [0.0, 0.0]
        self._redraw()

    # -- ما ينفّذه المستعمل ------------------------------------------------

    def _redraw(self) -> None:  # pragma: no cover - ينفّذه من يستعمل الصنف
        raise NotImplementedError
