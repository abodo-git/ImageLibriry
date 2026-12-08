"""شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image

import core
from core import (
    COLOUR_THRESHOLD_MAX,
    COLOUR_THRESHOLD_MIN,
    Entry,
    format_date_ltr,
    photo_count,
    picture_source,
)
from ui.base import ScreenBase, failure_text
from ui.theme import (
    BORDER,
    CARD,
    DANGER,
    MUTED,
    TEXT,
)
from ui.zoom import ZoomPane, scroll_delta_y, scroll_position

# ما يقيسه الرقم وما لا يقيسه: جملة واحدة، بلا اعتذار وبلا شرح طويل.
COLOUR_MEANING = (
    "الرقم مسافة لونية: أصغرها أقرب. والنسخة تُثبت بالبصمة الكاملة لا باللون."
)


class DetailScreen(ZoomPane, ScreenBase):
    """شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

    # ارتفاع محفوظ أسفل الصورة: سطر العنوان، سطر التحذير إن وُجد، صف التكبير،
    # وبطاقة المعلومات بأزرارها وشريط التشابه اللوني. الصورة تأخذ ما بقي، فلا
    # تدفع الأزرار خارج النافذة على شاشة قصيرة، ولا تُقصّ عند 1x.
    # قيس على إطار 1240x913: البطاقة مع الشريط تستهلك نحو 500 بكسل.
    DETAIL_RESERVED_HEIGHT = 520

    # حشوة إطار المعاينة. المساحة المقيسة هي مساحة الإطار كاملاً، والصورة
    # تُوضع داخل الحشوة، فتُطرح مرتين من القياس.
    DETAIL_PADDING = 8

    # آخر موضع للمؤشر على الصورة، ونقطة بداية السحب: تُعلن هنا لأن الشاشة
    # تُعاد بناؤها عند وصول المعاينة، فالحالة لا تُفترض موجودة.
    _detail_pointer: tuple[float, float] | None = None
    _detail_drag_from: tuple[float, float] | None = None
    _detail_drag_offset: tuple[float, float] = (0.0, 0.0)

    def show_detail(self, entry: Entry) -> None:
        self.current = entry

        def back(_event) -> None:
            self.show_library()

        def crop(_event) -> None:
            self.open_single_crop(entry, return_to_detail=True)

        def rename(_event) -> None:
            self._rename_dialog(entry)

        def delete(_event) -> None:
            self._delete_dialog(entry)

        def move(_event) -> None:
            self._move_dialog(entry)

        def link(_event) -> None:
            self._open_link_dialog(entry)

        def export(_event) -> None:
            self._export(entry, None)

        async def export_to(_event) -> None:
            try:
                folder = await self.file_picker.get_directory_path(
                    dialog_title="اختر مجلد التصدير"
                )
            except Exception as exc:  # pragma: no cover - يعتمد على البيئة
                self._error(failure_text("فتح منتقي المجلدات", exc))
                return
            if not folder:
                return
            self._export(entry, Path(folder))

        def unlink(_event) -> None:
            self.library.unlink_duplicate(entry.rel_path)
            self.show_detail(entry)
            self._toast("تم فك ربط الصورة من مجموعة التكرارات")

        group = self.library.duplicate_group_of(entry.rel_path)
        duplicate_section: list[ft.Control] = []
        if group:
            chips = [
                self._duplicate_chip(other)
                for member in group
                if member != entry.rel_path
                for other in [self.library.entries.get(member)]
                if other is not None
            ]
            duplicate_section = [
                ft.Divider(height=1, color=BORDER),
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.CONTENT_COPY_OUTLINED,
                            size=16,
                            color=MUTED,
                        ),
                        ft.Text(
                            f"صور مكررة مرتبطة ({len(group)})",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=TEXT,
                        ),
                        ft.Container(expand=True),
                        ft.TextButton(
                            "فك الربط",
                            icon=ft.Icons.LINK_OFF,
                            on_click=unlink,
                            style=ft.ButtonStyle(color=DANGER),
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Row(chips, wrap=True, spacing=8, run_spacing=8),
            ]

        info = ft.Container(
            bgcolor=CARD,
            border_radius=18,
            border=ft.Border.all(1, BORDER),
            padding=ft.Padding.all(18),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Column(
                                [
                                    ft.Text(
                                        entry.name,
                                        size=20,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT,
                                    ),
                                    ft.Text(
                                        format_date_ltr(entry.date, entry.time_known),
                                        size=13,
                                        color=MUTED,
                                    ),
                                    ft.Text(
                                        entry.rel_path,
                                        size=11,
                                        color="#94A3B8",
                                    ),
                                    ft.Text(
                                        "التصنيف: "
                                        + (self.library.folder_of(entry.rel_path) or "بدون تصنيف"),
                                        size=12,
                                        color=MUTED,
                                    ),
                                ],
                                spacing=2,
                                expand=True,
                                tight=True,
                            ),
                            ft.Icon(
                                ft.Icons.IMAGE_OUTLINED,
                                size=40,
                                color="#E2E8F0",
                            ),
                        ]
                    ),
                    ft.Row(
                        [
                            ft.FilledButton(
                                "قص المصغرة",
                                icon=ft.Icons.CROP,
                                on_click=crop,
                                style=self._button_style(),
                            ),
                            ft.OutlinedButton(
                                "إعادة تسمية",
                                icon=ft.Icons.EDIT_OUTLINED,
                                on_click=rename,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "نقل إلى تصنيف",
                                icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINED,
                                on_click=move,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "ربط كتكرار",
                                icon=ft.Icons.LINK,
                                on_click=link,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "تصدير",
                                icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                                tooltip="نسخة معدّلة بالدقة الأصلية في مجلد Edited",
                                on_click=export,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "تصدير إلى مجلد",
                                icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                                tooltip="اختر مجلداً للنسخة المعدّلة",
                                on_click=export_to,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "حذف",
                                icon=ft.Icons.DELETE_OUTLINE,
                                on_click=delete,
                                style=ft.ButtonStyle(
                                    color=DANGER,
                                    shape=ft.RoundedRectangleBorder(radius=12),
                                    padding=ft.Padding.symmetric(horizontal=16, vertical=14),
                                ),
                            ),
                        ],
                        wrap=True,
                        spacing=10,
                    ),
                    *duplicate_section,
                    *self._similar_strip(entry),
                ],
                spacing=14,
                tight=True,
            ),
        )

        preview_note = ""
        building = False
        ready: Path | None = None
        try:
            # المعاينة تحمل الدوران والتسوية، فالشاشة تعرض ما سيراه عند التصدير
            ready = self.library.cached_preview_path(entry)
        except Exception as exc:
            # السقوط إلى الأصل يعني عرضاً بلا دوران ولا تسوية وبلا سبب: من رفع
            # صورة مائلة يراها مائلة كما كانت ويظن أن تعديله لم يُحفظ.
            preview_note = (
                failure_text("تجهيز المعاينة", exc, entry.name)
                + " المعروضة نسخة الأصل كما حُفظت، بلا دوران أو تسوية؛"
                " والتصدير يطبّق التعديلات على أي حال."
            )
        if ready is not None:
            preview_src = str(ready)
        else:
            # لا تُعرض مصغّرة على أنها الصورة: البديل مصحوب بإعلان، والكاملة
            # تُبنى في الخلف - 164ms لصورة 12 ميغابكسل و404ms لـ48 كانت تجمّد
            # النافذة والصورة السابقة ما زالت على الشاشة بلا كلمة.
            building = not preview_note
            preview_src = str(entry.card_path or entry.thumb_path or entry.path)
            if building:
                preview_note = (
                    "تُجهَّز المعاينة الكاملة في الخلف. ما تراه الآن مصغّرة مؤقتة،"
                    " لا الصورة بدقتها."
                )
        remembered = getattr(self, "_preview_failure", None)
        if remembered is not None and remembered[0] == entry.rel_path:
            # فشل البناء في الخلف يُقال على الشاشة كما كان يُقال حين كان البناء
            # في المقدمة، وتُعرض نسخة الأصل بدل مصغّرة تُوهم أنها الصورة.
            preview_note = remembered[1]
            preview_src = str(entry.path)
            building = False

        note: list[ft.Control] = []
        if preview_note:
            note.append(
                ft.Container(
                    content=ft.Text(preview_note, size=11, color=MUTED),
                    bgcolor=CARD,
                    border_radius=12,
                    padding=12,
                )
            )

        self.root.content = self._page_shell(
            self._back_row("تفاصيل الصورة", back),
            self._detail_viewport(entry, preview_src),
            *note,
            self._detail_zoom_row(),
            info,
        )
        self._draw_detail(refresh=False)
        self.page.update()
        if building:
            self._build_preview_in_background(entry)

    # -- التكبير والتحريك ---------------------------------------------------

    def _detail_area(self) -> tuple[int, int]:
        """المساحة المتاحة للمعاينة قبل أن تُقاس: تخمين يُصحّحه on_size_change."""
        page_width = getattr(self.page, "width", None) or 1200
        page_height = getattr(self.page, "height", None) or 850
        return (
            max(320, page_width - 100),
            max(240, page_height - self.DETAIL_RESERVED_HEIGHT),
        )

    @staticmethod
    def _fit_inside(
        natural: tuple[int, int], area: tuple[int, int]
    ) -> tuple[int, int]:
        """أكبر حجم للصورة داخل مساحة، بلا تكبير فوق بكسل الصورة."""
        width, height = natural
        if width <= 0 or height <= 0:
            # صورة تالفة أو غير موجودة: المساحة تبقى، والرسالة من المعاينة
            return (area[0], area[1])
        scale = min(area[0] / width, area[1] / height, 1.0)
        return (max(1, round(width * scale)), max(1, round(height * scale)))

    def _detail_natural_size(self, preview_src: str) -> tuple[int, int]:
        """مقاس المعاينة بالبكسل، يُقرأ من رأس الملف لا من وحدات البكسل كاملة.

        عرض 48 ميغابكسل كاملاً على خيط الواجهة هو ما جُمّدت الشاشة بسببه من
        قبل.
        """
        try:
            with Image.open(preview_src) as image:
                return (int(image.width), int(image.height))
        except Exception:
            return (0, 0)

    def _detail_fit_size(self, preview_src: str) -> tuple[int, int]:
        """حجم الصورة عند 1x: أكبر ما يدخل في المساحة المتاحة."""
        return self._fit_inside(
            self._detail_natural_size(preview_src), self._detail_area()
        )

    def _detail_viewport(self, entry: Entry, preview_src: str) -> ft.Control:
        """نافذة الصورة: مساحة المعاينة كلها، والصورة بحجمها داخلها.

        الإطار كان يُبنى بحجم الصورة نفسها، فكان التكبير ينمو داخل صندوق
        صغير ثابت ولا يستعمل المساحة. الآن الإطار هو المساحة المتاحة، والصورة
        تتوسّطها عند 1x وتُقصّ عليها عند التكبير. والمساحة الحقيقية تصل بعد
        الرسم (``on_size_change``)، فالتخمين أولاً ثم القياس.

        التكبير عرض لا تعديل: الإحداثيات هنا بكسل شاشة، والملف والتصدير
        والقصّ ما زالت على إحداثيات الصورة.
        """
        natural = self._detail_natural_size(preview_src)
        area = self._detail_area()
        self._detail_natural = natural
        same_photo = getattr(self, "_detail_view_entry", None) == entry.rel_path
        zoom, offset = self._zoom, list(self._offset)
        self._reset_zoom(self._fit_inside(natural, area), area)
        if same_photo:
            # المعاينة الكاملة تصل في الخلف وتعيد رسم الشاشة: من كبّر أثناء
            # الانتظار لا يعود إلى 1x حين تصل.
            self._zoom = zoom
            self._offset = offset
            self._clamp_offset()
        self._detail_view_entry = entry.rel_path
        self._zoom_redraw = self._draw_detail
        self._detail_pointer = None
        self._detail_drag_from = None
        self._detail_drag_offset = (0.0, 0.0)

        self.detail_image = ft.Image(
            src=preview_src,
            fit=ft.BoxFit.FILL,
            error_content=ft.Icon(ft.Icons.IMAGE_OUTLINED, size=48, color="#475569"),
        )
        self.detail_stack = ft.Stack(
            [self.detail_image],
            width=area[0],
            height=area[1],
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )
        gesture = ft.GestureDetector(
            content=self.detail_stack,
            expand=True,
            drag_interval=16,
            on_pan_start=self._detail_pan_start,
            on_pan_update=self._detail_pan_update,
            on_pan_end=self._detail_pan_end,
            on_scroll=self._detail_scroll,
        )
        return ft.Container(
            expand=True,
            bgcolor="#0B1220",
            border_radius=18,
            padding=self.DETAIL_PADDING,
            alignment=ft.Alignment.CENTER,
            on_size_change=self._detail_area_changed,
            content=gesture,
        )

    def _detail_area_changed(self, event) -> None:
        """المساحة الحقيقية للمعاينة تصل بعد الرسم: عندها يُقاس الحجم لا يُخمَّن.

        تغيير حجم النافذة يمرّ من هنا أيضاً، فيكبر الإطار وتكبر الصورة معه.
        """
        inset = 2 * self.DETAIL_PADDING
        width = int(round(getattr(event, "width", 0) or 0)) - inset
        height = int(round(getattr(event, "height", 0) or 0)) - inset
        if width < 40 or height < 40:
            return
        if (width, height) == tuple(self._viewport):
            return
        stack = getattr(self, "detail_stack", None)
        natural = getattr(self, "_detail_natural", None)
        if stack is None or natural is None:
            return
        self._viewport = (width, height)
        self._fit_size = self._fit_inside(natural, (width, height))
        stack.width = width
        stack.height = height
        self._clamp_offset()
        self._draw_detail()
        stack.update()

    def _detail_zoom_row(self) -> ft.Control:
        """أزرار التكبير ومستواه مكتوباً: من كبّر يرى كم كبّر."""
        self.detail_zoom_label = ft.Text("", size=12, color=MUTED)
        self.detail_zoom_hint = ft.Text("", size=11, color=MUTED)
        return ft.Row(
            [
                self.detail_zoom_label,
                self.detail_zoom_hint,
                ft.Container(expand=True),
                ft.TextButton(
                    "تصغير",
                    icon=ft.Icons.ZOOM_OUT,
                    tooltip="تصغير الصورة",
                    on_click=self._detail_zoom_out,
                ),
                ft.TextButton(
                    "تكبير",
                    icon=ft.Icons.ZOOM_IN,
                    tooltip="تكبير الصورة حول المؤشر، أو حول مركزها",
                    on_click=self._detail_zoom_in,
                ),
                ft.TextButton(
                    "ملء",
                    icon=ft.Icons.FIT_SCREEN,
                    tooltip="إرجاع الصورة إلى حجم النافذة",
                    on_click=self._detail_zoom_fit,
                ),
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _detail_pan_start(self, event: ft.DragStartEvent) -> None:
        position = event.local_position
        self._detail_pointer = (position.x, position.y)
        self._detail_drag_from = (position.x, position.y)
        self._detail_drag_offset = (self._offset[0], self._offset[1])

    def _detail_pan_update(self, event: ft.DragUpdateEvent) -> None:
        start = getattr(self, "_detail_drag_from", None)
        if start is None or self._zoom <= 1.0:
            # عند 1x الصورة تساوي النافذة: لا شيء لتحريكه، والسحب لا يفعل شيئاً
            return
        position = event.local_position
        self._detail_pointer = (position.x, position.y)
        self._pan_to(
            self._detail_drag_offset[0] + (position.x - start[0]),
            self._detail_drag_offset[1] + (position.y - start[1]),
        )

    def _detail_pan_end(self, _event) -> None:
        self._detail_drag_from = None

    def _detail_scroll(self, event) -> None:
        """عجلة الفأرة: تكبير حول المؤشر نفسه، لا حول مركز الصورة."""
        delta = scroll_delta_y(event)
        if not delta:
            return
        point = scroll_position(event)
        if point is not None:
            self._detail_pointer = point
        self._zoom_by(1.15 if delta < 0 else 1 / 1.15, self._detail_anchor())

    def _detail_anchor(self) -> tuple[float, float]:
        """ما تحت المؤشر يبقى تحت المؤشر: من كبّر على وجه يريد أن يبقى الوجه مكانه."""
        point = getattr(self, "_detail_pointer", None)
        if point is None:
            return (0.5, 0.5)
        return self._image_point(point[0], point[1])

    def _detail_zoom_in(self, _event=None) -> None:
        self._zoom_by(1.25, self._detail_anchor())

    def _detail_zoom_out(self, _event=None) -> None:
        self._zoom_by(1 / 1.25, self._detail_anchor())

    def _detail_zoom_fit(self, _event=None) -> None:
        self._reset_zoom_view()

    def _draw_detail(self, refresh: bool = True) -> None:
        image = getattr(self, "detail_image", None)
        if image is None:
            return
        width, height = self._image_screen_size()
        image.width = width
        image.height = height
        image.left = self._offset[0]
        image.top = self._offset[1]
        label = getattr(self, "detail_zoom_label", None)
        if label is not None:
            label.value = "×" + f"{self._zoom:.2f}".rstrip("0").rstrip(".")
        hint = getattr(self, "detail_zoom_hint", None)
        if hint is not None:
            hint.value = "اسحب الصورة لتحريكها" if self._zoom > 1.0 else ""
        if refresh:
            for control in (image, label, hint):
                if control is not None:
                    control.update()

    def _build_preview_in_background(self, entry: Entry) -> None:
        """يبني المعاينة على خيط عمل، ويعيد الشاشة على الصورة الحقيقية.

        الفحص يتحقق أن الشاشة ما زالت على الصورة نفسها: من فتح صورة أخرى في
        الأثناء لا تُستبدل صورته بمعاينة الصورة السابقة.
        """

        def work() -> None:
            try:
                path = self.library.preview_path(entry)
            except Exception as exc:
                message = (
                    failure_text("تجهيز المعاينة", exc, entry.name)
                    + " المعروضة نسخة الأصل كما حُفظت، بلا دوران أو تسوية؛"
                    " والتصدير يطبّق التعديلات على أي حال."
                )
                self.on_ui_thread(lambda: self._preview_failed(entry, message))
                return
            self.on_ui_thread(lambda: self._show_built_preview(entry, path))

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            work()
        else:
            runner(work)

    def _preview_failed(self, entry: Entry, message: str) -> None:
        """يقول على الشاشة سبب تعذّر المعاينة، لا في رسالة عابرة وحدها."""
        self._preview_failure = (entry.rel_path, message)
        if self.current is entry:
            self.show_detail(entry)
        else:
            self._error(message)

    def _show_built_preview(self, entry: Entry, _path: Path) -> None:
        """يعيد رسم الشاشة بعد أن صارت المعاينة جاهزة (ومنها تُقرأ من القرص)."""
        if self.current is entry:
            self.show_detail(entry)

    def _export(self, entry: Entry, folder: Path | None) -> None:
        """يكتب نسخة معدّلة بالدقة الأصلية، بجوار الصورة أو في مجلد مختار."""
        lost: list[str] = []
        try:
            target = self.library.export_entry(entry, folder, lost=lost)
        except Exception as exc:
            self._error(failure_text("التصدير", exc, entry.name))
            return
        if folder is None:
            message = f"تم التصدير إلى مجلد {target.parent.name}: {target.name}"
        else:
            message = f"تم التصدير إلى {target.parent}: {target.name}"
        if lost:
            # "تم التصدير" وحدها تجعل المستخدم يظن أن كل شيء انتقل
            self._error(
                f"{message}، ولم تُنقل بيانات EXIF: {lost[0]}."
                " الأصل لم يُمسّ، وبياناته كما هي فيه."
            )
            return
        self._toast(message)

    def _rename_dialog(self, entry: Entry) -> None:
        field = ft.TextField(
            value=entry.name,
            autofocus=True,
            label="اسم الصورة",
            border=self._input_border(),
        )

        def save(_event) -> None:
            name = (field.value or "").strip()
            if not name:
                field.error = "اكتب اسماً للصورة"
                field.update()
                return
            self.page.pop_dialog()
            self.library.rename(entry, name)
            self.show_detail(entry)
            self._toast(f"سُمّيت الصورة «{name}»")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("إعادة تسمية الصورة"),
            content=field,
            actions=[
                ft.TextButton("إلغاء", on_click=lambda _event: self.page.pop_dialog()),
                ft.FilledButton("حفظ", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _delete_dialog(self, entry: Entry) -> None:
        purge = ft.Checkbox(
            label="حذف نهائي من المكتبة",
            value=False,
            tooltip="يُرسل الملف إلى سلة محذوفات النظام"
            if core.RECYCLE_AVAILABLE
            else "يُحذف الملف من القرص نهائياً",
        )

        def confirm(_event) -> None:
            self.page.pop_dialog()
            if purge.value:
                self.library.purge(entry)
                self.show_library()
                self._toast(f"حُذفت «{entry.name}» نهائياً")
                return
            self.library.trash(entry)
            self.show_library()
            self._toast_undo(
                f"نُقلت «{entry.name}» إلى السلة",
                lambda: self._undo_trash(entry),
            )

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("حذف الصورة"),
            content=ft.Column(
                [
                    ft.Text(f'هل تريد حذف "{entry.name}"؟'),
                    ft.Text(
                        "ستُنقل إلى سلة البرنامج ويمكن استرجاعها من الشريط "
                        "الجانبي، أو التراجع من الرسالة مباشرةً.",
                        size=11,
                        color=MUTED,
                    ),
                    purge,
                ],
                tight=True,
                spacing=12,
            ),
            actions=[
                ft.TextButton("إلغاء", on_click=lambda _event: self.page.pop_dialog()),
                ft.FilledButton(
                    "حذف",
                    on_click=confirm,
                    style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _move_dialog(self, entry: Entry) -> None:
        current = self.library.folder_of(entry.rel_path)
        categories = [""] + [category for category in self.library.categories() if category]
        dropdown = ft.Dropdown(
            label="التصنيف الجديد",
            value=current,
            options=[
                ft.DropdownOption(key=value, text=value or "بدون تصنيف (الجذر)")
                for value in categories
            ],
            border=self._input_border(),
        )

        def save(_event) -> None:
            target = dropdown.value or ""
            self.page.pop_dialog()
            self.library.move_to_category(entry, target)
            self.show_detail(entry)
            # الهدف بالاسم: "التصنيف الجديد" لا تقول أين ذهبت الصورة، وقد يكون
            # اختيار القائمة قد انزلق إلى تصنيف آخر.
            if target:
                self._toast(f"نُقلت الصورة إلى «{target}»")
            else:
                self._toast("نُقلت الصورة إلى الجذر، بلا تصنيف")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("نقل إلى تصنيف"),
            content=ft.Column(
                [
                    dropdown,
                    ft.Text(
                        "يمكنك إنشاء تصنيف جديد من الشريط الجانبي في الشاشة الرئيسية.",
                        size=11,
                        color=MUTED,
                    ),
                ],
                tight=True,
                spacing=10,
            ),
            actions=[
                ft.TextButton("إلغاء", on_click=lambda _event: self.page.pop_dialog()),
                ft.FilledButton("نقل", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _colour_threshold_value(self) -> float:
        """الحد المستعمل الآن: تعديل مؤقت هنا، إلا أن يُغيَّر الإعداد بعده.

        شريط هذه النافذة تعديل على ما يُعرض الآن، لا على الإعداد المحفوظ: من
        ينظر في صورة لا يغيّر رقم كل الصور بلا أن يقول. ويبقى ما اختاره ما دام
        الإعداد كما تركه؛ فإذا غُيِّر في الإعدادات فهو الأحدث، وهو ما يُقرأ.
        النسخة القديمة كانت تبقى بعد تغيير الإعداد فتحجبه إلى الأبد.
        """
        stored = self.library.colour_threshold()
        override = getattr(self, "_threshold_override", None)
        if override is not None and getattr(self, "_threshold_override_at", None) == stored:
            return override
        return stored

    def _similar_strip(self, entry: Entry) -> list[ft.Control]:
        """ما يشبه هذه الصورة في اللون، في قسمه وحده.

        ليست «مكررة»: صورتان متقاربتان في اللون قد تكونان صورتين مختلفتين
        تماماً. لا شيء هنا يُحدَّد تلقائياً، ولا زر جماعي يصل إليه.
        """
        threshold = self._colour_threshold_value()
        found = self.library.similar_by_colour(
            entry.rel_path, threshold=threshold, limit=12
        )
        chips = [
            self._similar_chip(other, distance)
            for member, distance in found
            for other in [self.library.entries.get(member)]
            if other is not None
        ]
        if self.library.colour_of(entry.rel_path) is None:
            heading = "أقرب الصور لوناً"
            note = "لم تُحسب بصمة هذه الصورة بعد؛ تُحسب في الخلف وتظهر هنا بعدها."
        elif not chips:
            # صفر مجرّد يُقرأ عطلاً؛ «لا صورة داخل 10» يُقرأ قياساً.
            heading = f"لا صورة داخل {threshold:.0f}"
            note = COLOUR_MEANING
        else:
            heading = f"أقرب الصور لوناً ({photo_count(len(chips))})"
            note = COLOUR_MEANING
        return [
            ft.Divider(height=1, color=BORDER),
            ft.Row(
                [
                    ft.Icon(ft.Icons.PALETTE_OUTLINED, size=16, color=MUTED),
                    ft.Text(
                        heading,
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=TEXT,
                    ),
                    ft.Container(expand=True),
                    ft.Text("حد التشابه", size=11, color=MUTED),
                    ft.Slider(
                        min=COLOUR_THRESHOLD_MIN,
                        max=COLOUR_THRESHOLD_MAX,
                        divisions=int(COLOUR_THRESHOLD_MAX - COLOUR_THRESHOLD_MIN),
                        value=threshold,
                        label="{value}",
                        width=180,
                        on_change_end=self._set_colour_threshold,
                    ),
                    ft.Text(f"{threshold:.0f}", size=11, color=MUTED, width=22),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Text(note, size=11, color=MUTED),
            # صف واحد يتمرر أفقياً: بطاقة التفاصيل تنمو مع كل سطر، وسطران
            # من الصور يدفعان أزرار الحذف والنقل خارج الشاشة القصيرة.
            *(
                [ft.Row(chips, spacing=8, height=52, scroll=ft.ScrollMode.AUTO)]
                if chips
                else []
            ),
        ]

    def _similar_chip(self, other: Entry, distance: float) -> ft.Control:
        """صورة قريبة في اللون: تُفتح عند الضغط، ولا تُحدَّد بشيء."""
        source = picture_source(other)
        return ft.Container(
            on_click=lambda _event, item=other: self.show_detail(item),
            tooltip=f"المسافة اللونية {distance:.1f}",
            bgcolor="#F8FAFC",
            border=ft.Border.all(1, BORDER),
            border_radius=10,
            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
            content=ft.Row(
                [
                    ft.Container(
                        width=34,
                        height=34,
                        border_radius=8,
                        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                        image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
                    ),
                    ft.Column(
                        [
                            ft.Text(
                                other.name,
                                size=11,
                                color=TEXT,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                width=130,
                            ),
                            # الرقم مرئي لا في تلميح: 0.6 و9.4 ليسا الشيء نفسه.
                            ft.Text(
                                f"{distance:.1f}",
                                size=10,
                                color=MUTED,
                                width=130,
                            ),
                        ],
                        spacing=0,
                        tight=True,
                    ),
                ],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
        )

    def _set_colour_threshold(self, event) -> None:
        """الحد يراه المستخدم ويغيّره: الرقم ليس قراري أنا.

        التغيير هنا مؤقت ويُنسى حين يُغيَّر الإعداد، ولا يُكتب في الإعداد: رقم
        كل الصور يُغيَّر من مكان واحد يقوله للمستخدم إنه رقم كل الصور.
        """
        self._threshold_override = float(event.control.value)
        self._threshold_override_at = self.library.colour_threshold()
        if self.current is not None:
            self.show_detail(self.current)

    def _duplicate_chip(self, other: Entry) -> ft.Control:
        source = picture_source(other)
        return ft.Container(
            on_click=lambda _event, item=other: self.show_detail(item),
            bgcolor="#F8FAFC",
            border=ft.Border.all(1, BORDER),
            border_radius=10,
            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
            content=ft.Row(
                [
                    ft.Container(
                        width=34,
                        height=34,
                        border_radius=8,
                        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                        image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
                    ),
                    ft.Column(
                        [
                            ft.Text(
                                other.name,
                                size=11,
                                color=TEXT,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                width=130,
                            ),
                            ft.Text(
                                format_date_ltr(other.date, other.time_known),
                                size=9,
                                color=MUTED,
                            ),
                        ],
                        spacing=0,
                        tight=True,
                    ),
                ],
                spacing=6,
                tight=True,
            ),
        )

    def _similar_in_link(self, entry: Entry) -> list[ft.Control]:
        """قسم التشابه داخل نافذة الربط: بلا مربع اختيار وبلا تحديد جماعي.

        من هنا يربط المستخدم ما يراه نسخة. ما يشبه لونياً يُعرض ليقرر، لا
        ليُختار عنه: مربع اختيار واحد هنا يجعل «يشبه» و«نسخة» صفاً واحداً.
        """
        threshold = self._colour_threshold_value()
        found = self.library.similar_by_colour(
            entry.rel_path, threshold=threshold, limit=8
        )
        chips = [
            self._similar_chip(other, distance)
            for member, distance in found
            for other in [self.library.entries.get(member)]
            if other is not None
        ]
        # بلا بصمة لا يعني «لا شيء يشبهها»: يعني أن المقارنة لم تحدث بعد.
        # إخفاء القسم كله كان يُقرأ «لا يوجد»، وهو كلام عن صورة لم تُقَس.
        pending = self.library.colour_of(entry.rel_path) is None
        if not chips and not pending:
            return []
        heading = (
            "أقرب الصور لوناً"
            if pending
            else f"أقرب الصور لوناً ({photo_count(len(chips))})"
        )
        lines: list[ft.Control] = [
            ft.Row(
                [
                    ft.Icon(ft.Icons.PALETTE_OUTLINED, size=14, color=MUTED),
                    ft.Text(
                        heading,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=TEXT,
                    ),
                ],
                spacing=6,
            )
        ]
        if pending:
            lines.append(
                ft.Text(
                    "لم تُحسب بصمة هذه الصورة بعد؛ تُحسب في الخلف وتظهر هنا بعدها.",
                    size=10,
                    color=MUTED,
                )
            )
        else:
            lines.append(
                ft.Text(
                    "للعلم فقط: لا مربع اختيار هنا، والربط يبقى لما تختاره أنت.",
                    size=10,
                    color=MUTED,
                )
            )
            lines.append(ft.Text(COLOUR_MEANING, size=10, color=MUTED))
            lines.append(ft.Row(chips, wrap=True, spacing=8, run_spacing=8))
        return [
            ft.Container(
                bgcolor="#F1F5F9",
                border_radius=12,
                padding=10,
                content=ft.Column(lines, spacing=6, tight=True),
            )
        ]

    def _open_link_dialog(self, entry: Entry) -> None:
        group = self.library.duplicate_group_of(entry.rel_path) or []
        checked: set[str] = {member for member in group if member != entry.rel_path}
        error_text = ft.Text("", size=11, color=DANGER)
        list_view = ft.ListView(height=320, spacing=4)
        search_field = ft.TextField(
            hint_text="ابحث عن صورة لربطها...",
            prefix_icon=ft.Icons.SEARCH,
            border=self._input_border(),
            on_change=lambda event: rebuild(event),
        )

        def rebuild(_event=None) -> None:
            query = (search_field.value or "").strip().lower()
            rows: list[ft.Control] = []
            for other in self.library.all_entries():
                if other.rel_path == entry.rel_path:
                    continue
                haystack = (f"{other.name} {other.date:%Y-%m-%d} {other.rel_path}").lower()
                if query and query not in haystack:
                    continue

                checkbox = ft.Checkbox(
                    value=other.rel_path in checked,
                    on_change=lambda event, rel=other.rel_path: (
                        checked.add(rel) if event.control.value else checked.discard(rel)
                    ),
                )
                source = picture_source(other)
                rows.append(
                    ft.Row(
                        [
                            checkbox,
                            ft.Container(
                                width=44,
                                height=44,
                                border_radius=8,
                                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                                image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
                            ),
                            ft.Column(
                                [
                                    ft.Text(
                                        other.name,
                                        size=12,
                                        color=TEXT,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        format_date_ltr(other.date, other.time_known)
                                        + " · "
                                        + (self.library.folder_of(other.rel_path) or "بدون تصنيف"),
                                        size=10,
                                        color=MUTED,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                                spacing=0,
                                tight=True,
                                expand=True,
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    )
                )

            if not rows:
                rows.append(ft.Text("لا توجد صور أخرى مطابقة.", size=12, color=MUTED))
            list_view.controls = rows
            if _event is not None:
                list_view.update()

        def save(_event) -> None:
            members = [entry.rel_path] + sorted(checked)
            try:
                self.library.link_duplicates(members)
            except ValueError as exc:
                error_text.value = str(exc)
                error_text.update()
                return
            self.page.pop_dialog()
            self.show_detail(entry)
            self._toast(
                f"تم ربط {photo_count(len(members), accusative=True)} كتكرارات"
            )

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("ربط صور كتكرار"),
                content=ft.Container(
                    width=520,
                    content=ft.Column(
                        [
                            ft.Text(
                                "اختر الصور التي تعتبرها نسخاً مكررة من هذه الصورة. لن يُحذف أي ملف.",
                                size=12,
                                color=MUTED,
                            ),
                            *self._similar_in_link(entry),
                            search_field,
                            list_view,
                            error_text,
                        ],
                        tight=True,
                        spacing=10,
                    ),
                ),
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        on_click=lambda _event: self.page.pop_dialog(),
                    ),
                    ft.FilledButton("ربط", on_click=save),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )
        rebuild()

    # ------------------------------------------------------------------
    # شاشة القص
    # ------------------------------------------------------------------
