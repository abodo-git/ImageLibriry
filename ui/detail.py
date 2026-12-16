"""شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

from __future__ import annotations

import contextlib
import sqlite3
from datetime import datetime
from pathlib import Path

import flet as ft
from PIL import Image

import core
from core import (
    Entry,
    folder_example,
    format_date_ltr,
    isolate_ltr,
    parse_date_input,
    parse_timestamp_parts,
    photo_count,
    picture_source,
)
from ui import colour_list
from ui.base import (
    GONE_FILE,
    ScreenBase,
    failure_text,
    gone_action_text,
    photo_label,
)
from ui.library import file_is_there
from ui.theme import (
    BORDER,
    CARD,
    DANGER,
    MUTED,
    TEXT,
)
from ui.zoom import ZoomPane, fit_inside


class DetailScreen(ZoomPane, ScreenBase):
    """شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

    # ارتفاع محفوظ أسفل الصورة: سطر العنوان، سطر التحذير إن وُجد، صف التكبير،
    # وبطاقة المعلومات بأزرارها وشريط التشابه اللوني. الصورة تأخذ ما بقي، فلا
    # تدفع الأزرار خارج النافذة على شاشة قصيرة، ولا تُقصّ عند 1x.
    # قيس على إطار 1240x913: البطاقة مع الشريط تستهلك نحو 500 بكسل.
    DETAIL_RESERVED_HEIGHT = 520

    # أرضية المعاينة: أقل ارتفاع تُرى فيه الصورة أكبر من مربّعها في الشبكة.
    # عند 920x640 كان الباقي بعد البطاقة 98 بكسل، فصارت الصورة نحو 150x100
    # داخل شريط عريض - والصورة تُفتح لتُرى. حين لا يكفي الارتفاع تُمرَّر
    # الشاشة، فلا يخرج زر ولا سطر، وحين يكفي لا يتغيّر شيء.
    DETAIL_MIN_PREVIEW = 240

    # حشوة إطار المعاينة. المساحة المقيسة هي مساحة الإطار كاملاً، والصورة
    # تُوضع داخل الحشوة، فتُطرح مرتين من القياس.
    DETAIL_PADDING = 8

    # آخر موضع للمؤشر على الصورة، ونقطة بداية السحب: تُعلن هنا لأن الشاشة
    # تُعاد بناؤها عند وصول المعاينة، فالحالة لا تُفترض موجودة.
    _detail_pointer: tuple[float, float] | None = None
    _detail_drag_from: tuple[float, float] | None = None
    _detail_drag_offset: tuple[float, float] = (0.0, 0.0)

    def show_detail(self, entry: Entry) -> None:
        """يرسم شاشة التفاصيل، ويقول سبب تعذّر ذلك بدل نقرة بلا أثر.

        البناء يقرأ الفهرس في مواضع كثيرة (التصنيف، ومجموعة التكرار، والألوان
        القريبة)، وأي فشل قراءة كان يخرج من المعالج ويترك شاشة المكتبة كما هي
        بلا كلمة — قيس (08:05) على ``folder_of``: الاستثناء خرج، ولم تُقل كلمة،
        والشجرة القديمة باقية (``same_content=True``). أي أن نقرة على صورة لا
        تفتح شيئاً ولا تقول لماذا.
        """
        previous = self.current
        try:
            self._show_detail(entry)
        except (OSError, ValueError, sqlite3.Error) as exc:
            # الحالة لا تدّعي شاشة ليست هناك: ``current`` يعود كما كان.
            self.current = previous
            self._error(failure_text("رسم شاشة التفاصيل", exc))

    def _show_detail(self, entry: Entry) -> None:
        """جسم البناء: ``show_detail`` هو الباب المحروس عليه."""
        self.current = entry
        # الفعل الذي لا يمكن أن ينجح يُمنع قبل الضغط: زرّ «قص المصغرة» على
        # صورة ملفها غائب لا معنى له، ورسالة بعد الضغط أسوأ من زرّ معطّل يقول
        # سببه في تلميحه.
        present = file_is_there(entry)
        gone_note = None if present else GONE_FILE

        def back(_event) -> None:
            self.show_library()

        def crop(_event) -> None:
            self.open_single_crop(entry, return_to_detail=True)

        def rename(_event) -> None:
            self._rename_dialog(entry)

        def fix_date(_event) -> None:
            self._date_dialog(entry)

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
            except Exception:  # pragma: no cover - يعتمد على البيئة
                # لا نافذة اختيار: لا نقف عند الرسالة، بل نفتح حقلاً لمسار
                # المجلد، بنفس الطريق الذي أثبته حوار مجلد المكتبة.
                self.open_export_folder_dialog(entry)
                return
            if not folder:
                return
            self._export(entry, Path(folder))

        def unlink(_event) -> None:
            try:
                self.library.unlink_duplicate(entry.rel_path)
            except (OSError, ValueError, sqlite3.Error) as exc:
                # قيس (14:53): الزرّ يكتب في الفهرس بلا حارس، فقفل الفهرس يخرج
                # من المعالج فلا يُفكّ الربط ولا تُقال كلمة، والزرّ يبدو معطّلاً.
                self._error(failure_text("فك ربط الصورة", exc, photo_label(entry)))
                return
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
                                    # تاريخ مُخمَّن يُقال إنه مخمَّن: الصورة بلا
                                    # تاريخ في اسمها ولا في بياناتها تُؤرَّخ
                                    # بتاريخ تعديل الملف، وهو تاريخ النسخ لا
                                    # التصوير.
                                    ft.Text(
                                        "هذا التاريخ من وقت تعديل الملف، لا من الصورة",
                                        size=11,
                                        color=MUTED,
                                        visible=entry.date_source == "mtime",
                                    ),
                                    # اسم الملف يسبق EXIF في الفحص، فالاسم قد
                                    # يحمل تاريخاً يخالف ما تقوله الصورة عن
                                    # نفسها. الصمت هنا كان يجعل التاريخين
                                    # يظهران بشكل واحد، والفرق بينهما فرق ثقة.
                                    ft.Text(
                                        "هذا التاريخ من اسم الملف، وقد يخالف"
                                        " تاريخ الصورة",
                                        size=11,
                                        color=MUTED,
                                        visible=entry.date_source == "name",
                                    ),
                                    # صفّ رُحّل من قبل أن يُسجَّل المصدر: لا
                                    # يُعرف من أين جاء تاريخه. والصمت هنا كان
                                    # يُقرأ «سليم»، وهو آخر ما هو عليه.
                                    ft.Text(
                                        "لا يُعرف من أين جاء هذا التاريخ،"
                                        " فتحقّق منه قبل أن تعتمد عليه",
                                        size=11,
                                        color=MUTED,
                                        visible=not entry.date_source,
                                    ),
                                    ft.TextButton(
                                        "صحّح التاريخ",
                                        icon=ft.Icons.EVENT_OUTLINED,
                                        on_click=fix_date,
                                        style=ft.ButtonStyle(
                                            color=MUTED,
                                            padding=ft.Padding.symmetric(
                                                horizontal=0, vertical=0
                                            ),
                                        ),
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
                                    # الملف ليس في مكانه: الشاشة كانت تعرض
                                    # مصغرة قديمة ومساراً وزرّ تصدير، ولا كلمة
                                    # عن أن الصورة نفسها ليست هناك. قيس ذلك:
                                    # 14 نصاً في الشاشة، ولا واحد يذكر الغياب.
                                    ft.Text(
                                        GONE_FILE + ": الاسم والتاريخ"
                                        " والقص محفوظة، والصورة نفسها ليست في"
                                        " مكانها، فلا تُعرض ولا تُصدَّر حتى يعود",
                                        size=12,
                                        color=DANGER,
                                        visible=not file_is_there(entry),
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
                                disabled=not present,
                                tooltip=gone_note,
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
                                disabled=not present,
                                tooltip=gone_note,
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
                                tooltip=gone_note or "نسخة معدّلة بالدقة الأصلية في مجلد Edited",
                                disabled=not present,
                                on_click=export,
                                style=self._outline_style(),
                            ),
                            ft.OutlinedButton(
                                "تصدير إلى مجلد",
                                icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                                tooltip=gone_note or "اختر مجلداً للنسخة المعدّلة",
                                disabled=not present,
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
                failure_text("تجهيز المعاينة", exc, photo_label(entry))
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
            scroll=self._detail_scrolls(),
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
            max(self.DETAIL_MIN_PREVIEW, page_height - self.DETAIL_RESERVED_HEIGHT),
        )

    def _detail_scrolls(self) -> bool:
        """هل تحتاج الشاشة تمريراً كي تحتفظ المعاينة بأرضيتها؟

        الشاشة بلا تمرير تعطي المعاينة ما تبقّى بعد البطاقة، فتنكمش الصامتة
        إلى شريط. القرار هنا لأن الارتفاع وحده يعرفه، والاختبار يقيس أثره.
        """
        page_height = getattr(self.page, "height", None) or 850
        return page_height < self.DETAIL_RESERVED_HEIGHT + self.DETAIL_MIN_PREVIEW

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
        # مركز الحجم القديم قبل إعادة الضبط: به يُعرف هل الإزاحة الحالية اختارها
        # المستخدم أم هي مجرد مركز قديم.
        was_centred = list(self._offset) == self._centred_offset()
        zoom, offset = self._zoom, list(self._offset)
        self._reset_zoom(fit_inside(natural, area), area)
        if same_photo and (zoom != 1.0 or not was_centred):
            # المعاينة الكاملة تصل في الخلف وتعيد رسم الشاشة: من كبّر أو سحب
            # أثناء الانتظار لا يعود إلى 1x ولا يقفز حين تصل.
            # أما صورة عند 1x لم يمسّها أحد فلا تُثبَّت على مركز حجمها القديم:
            # المعاينة الكاملة أكبر من المصغّرة المؤقتة، فمركزها يختلف، وكان
            # التثبيت يترك الصورة خارج المركز. وهذا سباق ظهر في بوابة ويندوز
            # (مرة في تشغيلين: [390, 0] مقابل [286, 0])، لا خطأ في حساب المركز.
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
        if self._detail_scrolls():
            # عمود يُمرَّر لا يمنح أرضية لطفل متمدد: الارتفاع يُثبَّت صراحة
            return ft.Container(
                height=area[1],
                bgcolor="#0B1220",
                border_radius=18,
                padding=self.DETAIL_PADDING,
                alignment=ft.Alignment.CENTER,
                on_size_change=self._detail_area_changed,
                content=gesture,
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
        old_fit = getattr(self, "_fit_size", None) or (0, 0)
        self._viewport = (width, height)
        self._fit_size = fit_inside(natural, (width, height))
        stack.width = width
        stack.height = height
        if self._zoom == 1.0:
            # الوسط يُعاد حسابه لا يُقيَّد فقط: التخمين الأول جرى على عرض النافذة
            # قبل القياس، فبقيت الصورة ملتصقة بحافة واحدة بعد أن تغيّر العرض.
            self._offset = self._centred_offset()
        else:
            # من كبّر يبقى على منطقته: الموضع يُقاس بنسبة تغيّر الحجم.
            # وإن كان الحجم القديم غير معروف (صفر) فالموضع **يبقى** ثم يُقيَّد،
            # ولا يُصفَّر: التصفير كان يلقي سحب المستخدم لأن قياساً سابقاً لم
            # يقع بعد. قيس ذلك في بوابة ويندوز: [137.5, -92.8] صارت [0, -92.8]
            # في تشغيل وسقط الاختبار، ثم مرّ في إعادة إرسال نفس الـcommit.
            old_width, old_height = old_fit[0], old_fit[1]
            self._offset = [
                self._offset[0] * (self._fit_size[0] / old_width)
                if old_width
                else self._offset[0],
                self._offset[1] * (self._fit_size[1] / old_height)
                if old_height
                else self._offset[1],
            ]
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
        self._wheel_zoom(event, self._detail_anchor(), self._remember_detail_pointer)

    def _remember_detail_pointer(self, point: tuple[float, float]) -> None:
        self._detail_pointer = point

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
                    failure_text("تجهيز المعاينة", exc, photo_label(entry))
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

    def open_export_folder_dialog(self, entry: Entry) -> None:
        """يفتح حوار مجلد التصدير، ويقول سبب تعذّره بدل حوار لا يظهر."""
        try:
            self._open_export_folder_dialog(entry)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار التصدير", exc))

    def _open_export_folder_dialog(self, entry: Entry) -> None:
        """التصدير إلى مجلد بمسار مكتوب، حين لا تفتح نافذة اختيار.

        ولا سقوط إلى المجلد الافتراضي عند مسار خاطئ: ملفٌ يهبط حيث لم يطلبه
        أحد أسوأ من ملف لم يهبط، لأن صاحبه يبحث في المجلد الذي كتبه فلا يجده
        ويظنّ التصدير معطلاً.
        """
        note = ft.Text(
            "لم تُفتح نافذة اختيار المجلدات: هذه البيئة لا توفّر نافذة اختيار. "
            "اكتب مسار المجلد هنا، هكذا:",
            size=12,
            color=MUTED,
        )
        field = ft.TextField(label="مسار المجلد", autofocus=True)
        example = ft.Text(
            isolate_ltr(folder_example()),
            size=11,
            color=MUTED,
            no_wrap=True,
            max_lines=1,
        )
        error = ft.Text("", size=12, color=DANGER)
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text("تصدير إلى مجلد"),
                content=ft.Column(
                    [note, field, example, error], tight=True, spacing=8, width=420
                ),
                actions=[
                    ft.FilledButton(
                        "صدّر إلى هذا المجلد",
                        icon=ft.Icons.SAVE_ALT,
                        on_click=lambda _event: self._export_to_path(entry, field, error),
                        style=self._button_style(),
                    ),
                    ft.TextButton(
                        "إغلاق", on_click=lambda _event: self.close_dialog()
                    ),
                ],
            )
        )

    def _export_to_path(
        self, entry: Entry, field: ft.TextField, error: ft.Text
    ) -> None:
        """يصدّر إلى المسار المكتوب، أو يرفض في مكانه بلا كتابة أي ملف."""
        raw = (field.value or "").strip()
        if not raw:
            error.value = "اكتب مسار مجلد أولاً"
            self.page.update()
            return
        folder = Path(raw.strip('"')).expanduser()
        if not folder.exists():
            error.value = f"لا يوجد مجلد بهذا المسار: {folder}"
            self.page.update()
            return
        if not folder.is_dir():
            # ملف موجود مكتوب في حقل مجلد: يُقال إنه ملف، لا إنه غير موجود.
            error.value = f"هذا مسار ملف لا مجلد: {folder}"
            self.page.update()
            return
        # الحوار لا يُغلق قبل أن ينجح التصدير: مسار موجود لكنه غير قابل
        # للكتابة (قرص ممتلئ، صلاحية) كان يُغلق الحوار ويُبلّغ برسالة عابرة.
        ok, caveat, message = self._export(entry, folder, in_place=error)
        if not ok:
            return
        self.close_dialog()
        if not caveat:
            # النجاح كان صامتاً هنا: الحوار يُغلق، والملف يهبط، ولا كلمة تقول
            # أين هبط. قيس (05:19) بالضغط على الزرّين: `p-edited.jpg` في
            # المجلد المكتوب، وصفر رسائل بعد الإغلاق — لأن الرسالة تُبنى في
            # `_export` وتُرمى حين يكون `in_place` سطرَ الحوار. ومن كتب مساراً
            # بيده لا بد أن يقرأ أنه نجح وأين، وإلا بحث في كل مجلد.
            self._toast(message)
            return
        # بعد الإغلاق لا قبله: التحذير كان يُكتب في سطر الحوار ثم يُغلق
        # الحوار في اللحظة نفسها، فلا يقرأه أحد، ويبقى المستخدم يبني على
        # ملف نُزعت بياناته بلا أن يعلم.
        self._error(caveat)

    def _export(
        self, entry: Entry, folder: Path | None, in_place: ft.Text | None = None
    ) -> tuple[bool, str, str]:
        """يكتب نسخة معدّلة بالدقة الأصلية، بجوار الصورة أو في مجلد مختار.

        ``in_place`` هو سطر الخطأ في حوار مفتوح: الفشل يُكتب فيه ويبقى الحوار،
        فلا يفقد من كتب مساراً ما كتبه ولا يقرأ سبباً عابراً اختفى.

        ويعيد (نجح؟، تحذيراً يجب أن يُقرأ بعد نجاح الكتابة، رسالة النجاح).
        والرسالة تُعاد إلى المستدعي لا تُقال هنا: في حوار المسار تُقال بعد
        إغلاق الحوار، وما يُقال قبل الإغلاق يُمحى معه.

        والتحذير لا يُكتب في ``in_place``: ذاك سطر حوار يُغلق بعد النجاح
        فوراً، فما يُكتب فيه يُمحى في اللحظة نفسها. ومن كتب مساراً ونجح
        تصديره لا بد أن يعرف أن بياناته لم تُنقل قبل أن يبني على الملف.
        """
        lost: list[str] = []

        def complain(message: str) -> None:
            if in_place is None:
                self._error(message)
                return
            in_place.value = message
            self.page.update()

        if not file_is_there(entry):
            # نفس الجملة في كل مسار: القارئ يرى الفعل الذي ضغطه، ثم السبب
            # نفسه الذي تقوله البطاقة وشاشة التفاصيل.
            complain(gone_action_text("التصدير", entry))
            return False, "", ""
        try:
            target = self.library.export_entry(entry, folder, lost=lost)
        except Exception as exc:
            complain(
                failure_text(
                    "التصدير",
                    exc,
                    photo_label(entry),
                    # التصدير يكتب في مجلد اختاره المستخدم في هذا الحوار،
                    # لا في مجلد المكتبة: الرسالة تسمّي مكان الفشل الصحيح
                    # وتوجّه إلى الباب الذي يُصلحه.
                    place="المجلد الذي اخترته" if folder is not None else "مجلد المكتبة",
                    pick_another="من نافذة التصدير",
                    way_out=self._export_way_out(exc, folder),
                )
            )
            return False, "", ""
        if folder is None:
            message = f"تم التصدير إلى مجلد {target.parent.name}: {target.name}"
        else:
            message = f"تم التصدير إلى {target.parent}: {target.name}"
        if lost:
            # "تم التصدير" وحدها تجعل المستخدم يظن أن كل شيء انتقل
            caveat = (
                f"{message}، ولم تُنقل بيانات EXIF: {lost[0]}."
                " الأصل لم يُمسّ، وبياناته كما هي فيه."
            )
            if in_place is None:
                self._error(caveat)
                return True, "", ""
            return True, caveat, message
        if in_place is None:
            self._toast(message)
        return True, "", message

    @staticmethod
    def _export_way_out(exc: BaseException, folder: Path | None) -> str:
        """المخرج الذي ينفع في هذه الحالة وحدها.

        في التصدير شيئان قد يختفيا: الصورة المصدر، أو المجلد الذي كتبه
        المستخدم. «أعد التحديث» يُصلح الأولى (فيُقرأ ما بقي) ولا يفعل شيئاً
        للثانية، و«اختر مجلداً آخر» عكسها. فالمخرج يُختار من الشيء الذي اختفى
        فعلاً، لا من الجملة العامة.
        """
        if folder is None:
            return ""
        gone = getattr(exc, "filename", None)
        if gone is None:
            return ""
        with contextlib.suppress(TypeError, ValueError):
            if Path(gone) == Path(folder):
                return "اختر مجلداً آخر من نافذة التصدير."
        return ""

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
            self.close_dialog()
            try:
                self.library.rename(entry, name)
            except Exception as exc:
                # بلا هذا: الحوار يُغلق، والاستثناء لا يقرأه أحد، والاسم الجديد
                # يبقى في الشاشة حتى أول تحديث ثم يعود قديماً بلا تفسير.
                self._error(failure_text("إعادة تسمية الصورة", exc, photo_label(entry)))
                return
            self.show_detail(entry)
            self._toast(f"سُمّيت الصورة «{name}»")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("إعادة تسمية الصورة"),
            content=field,
            actions=[
                ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                ft.FilledButton("حفظ", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.open_dialog(dialog)

    def _date_dialog(self, entry: Entry) -> None:
        """يصحّح صاحب الصورة تاريخها: بيده، أو من اسم ملفها.

        والحقل لا يخترع وقتاً: من كتب تاريخاً بلا ساعة يبقى وقته مجهولاً، فلا
        يُعرض «00:00» على صورة لا نعرف ساعتها - وهي القاعدة نفسها التي بُني
        عليها تمييز الصفوف القديمة، وأول موضع تصل فيه إلى يد المستخدم.

        والقراءة من الاسم لا تُعرض إلا إذا كان في الاسم تاريخ: ``reread_date``
        تسقط إلى وقت تعديل الملف حين لا تجد تاريخاً في الاسم، فزرٌّ يبدو
        بريئاً كان سيستبدل تاريخاً كتبه صاحب الصورة بتاريخ نسخ الملف.
        """
        from_name = parse_timestamp_parts(Path(entry.rel_path).stem)
        current = (
            entry.date.strftime("%Y-%m-%d %H:%M")
            if entry.time_known
            else entry.date.strftime("%Y-%m-%d")
        )
        field = ft.TextField(
            value=current,
            autofocus=True,
            label="تاريخ الصورة",
            hint_text="2026-05-01 أو 2026-05-01 10:10",
            border=self._input_border(),
        )
        # الجملة من core: مصدر جديد بلا جملة كان يظهر «لا يُعرف» وهو معروف.
        source_note = core.date_source_note(entry.date_source)

        # مصدران حقيقيان ما زالا على القرص: بيانات الصورة نفسها، ووقت الملف.
        # الضغط عليهما يكتب التاريخ في الحقل قبل الحفظ، فيرى التاريخ الذي
        # سيقبله بدل أن يخمّنه مرة ثانية. ووقت الملف يُملأ تاريخاً بلا ساعة:
        # ساعة النسخ ليست ساعة التصوير، والتطبيق لا يدّعيها.
        taken = core.exif_taken_at(entry.path)
        try:
            copied_at = datetime.fromtimestamp(entry.path.stat().st_mtime)
        except OSError:  # pragma: no cover - ملف اختفى بين الفتح والقراءة
            copied_at = None
        chosen: dict[str, str | None] = {"source": None, "filled": None}

        def fill(value: str, source: str) -> None:
            field.value = value
            chosen["source"] = source
            chosen["filled"] = value
            field.update()

        source_buttons: list[ft.Control] = []
        if taken is not None:
            source_buttons.append(
                ft.TextButton(
                    "من بيانات الصورة",
                    icon=ft.Icons.IMAGE_SEARCH,
                    tooltip="وقت التصوير كما تقوله الصورة عن نفسها",
                    on_click=lambda _event: fill(
                        taken.strftime("%Y-%m-%d %H:%M"), "exif"
                    ),
                )
            )
        if copied_at is not None:
            source_buttons.append(
                ft.TextButton(
                    "من وقت الملف",
                    icon=ft.Icons.SCHEDULE,
                    tooltip="وقت نسخ الملف، وساعته غير معروفة",
                    on_click=lambda _event: fill(copied_at.strftime("%Y-%m-%d"), "mtime"),
                )
            )

        def save(_event) -> None:
            parts = parse_date_input(field.value or "")
            if parts is None:
                field.error = "اكتب التاريخ على شكل 2026-05-01 أو 2026-05-01 10:10"
                field.update()
                return
            self.close_dialog()
            # المصدر ما دام الحقل كما ملأه الزرّ؛ وأول تعديل يجعله تاريخه هو.
            source = (
                chosen["source"]
                if chosen["source"] is not None and field.value == chosen["filled"]
                else core.DATE_SOURCE_USER
            )
            try:
                self.library.set_date(entry, parts[0], parts[1], source)
            except Exception as exc:
                self._error(
                    failure_text("حفظ تاريخ الصورة", exc, photo_label(entry))
                )
                return
            self.show_detail(entry)
            self._toast(
                f"تاريخ الصورة صار {format_date_ltr(entry.date, entry.time_known)}"
            )

        def take_from_name(_event) -> None:
            self.close_dialog()
            try:
                self.library.reread_date(entry)
            except Exception as exc:  # pragma: no cover - يحتاج قرصاً فاشلاً
                self._error(
                    failure_text("قراءة التاريخ من الاسم", exc, photo_label(entry))
                )
                return
            self.show_detail(entry)
            self._toast(
                f"تاريخ الصورة صار {format_date_ltr(entry.date, entry.time_known)}"
            )

        content_items: list[ft.Control] = [
            field,
            ft.Text(source_note, size=11, color=MUTED),
        ]
        if source_buttons:
            content_items.append(
                ft.Row(
                    [
                        ft.Text("أو اقرأه من:", size=11, color=MUTED),
                        *source_buttons,
                    ],
                    spacing=4,
                    wrap=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )
            )
        content_items.append(
            ft.Text(
                "تاريخ بلا ساعة يعني وقتاً مجهولاً، فلا يُعرض وقت."
                + (
                    ""
                    if from_name is not None
                    else " واسم الملف لا يحمل تاريخاً يُقرأ."
                ),
                size=11,
                color=MUTED,
            )
        )

        actions: list[ft.Control] = [
            ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
        ]
        if from_name is not None:
            actions.append(
                ft.TextButton("اقرأ من اسم الملف", on_click=take_from_name)
            )
        actions.append(ft.FilledButton("حفظ", on_click=save))

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("تاريخ الصورة"),
            content=ft.Column(
                content_items,
                tight=True,
                spacing=10,
            ),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.open_dialog(dialog)

    def _delete_dialog(self, entry: Entry) -> None:
        purge = ft.Checkbox(
            label="حذف نهائي من المكتبة",
            value=False,
            tooltip="يُرسل الملف إلى سلة محذوفات النظام"
            if core.RECYCLE_AVAILABLE
            else "يُحذف الملف من القرص نهائياً",
        )

        def confirm(_event) -> None:
            self.close_dialog()
            self._apply_delete(entry, purge=bool(purge.value))

        confirm_button = ft.FilledButton(
            "حذف",
            on_click=confirm,
            style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
        )

        def on_purge_toggle(_event) -> None:
            # الزرّ يقول ما سيفعل. «حذف» على فعلين أحدهما لا رجعة فيه هو الاسم
            # نفسه على نتيجتين، ومن يقرأ الزرّ لا يقرأ التلميح.
            confirm_button.content = "حذف نهائياً" if purge.value else "حذف"
            with contextlib.suppress(Exception):  # pragma: no cover - حوار أُغلق
                confirm_button.update()

        purge.on_change = on_purge_toggle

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
                ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                confirm_button,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.open_dialog(dialog)

    def _apply_delete(self, entry: Entry, *, purge: bool) -> bool:
        """يحذف صورة كما طُلب، ويقول ما جرى، ويعيد True إذا وقع الحذف.

        الحذف النهائي لا رجعة فيه، فشله لا يُبتلع ولا يُقال «حُذفت» قبل أن
        يقع: نقرة ثانية على صورة يظنّها المستخدم ذاهبة قد تُفقد ما بقي منها.
        والنقل إلى السلة فشله يعني أن الملف ما زال في مكانه، فيُقال السبب.
        """
        if purge:
            try:
                self.library.purge(entry)
            except Exception as exc:
                self._error(failure_text("الحذف النهائي", exc, photo_label(entry)))
                return False
            self.show_library()
            self._toast(f"حُذفت «{entry.name}» نهائياً")
            return True
        try:
            self.library.trash(entry)
        except Exception as exc:
            self._error(failure_text("النقل إلى السلة", exc, photo_label(entry)))
            return False
        self.show_library()
        self._toast_undo(
            f"نُقلت «{entry.name}» إلى السلة",
            lambda: self._undo_trash(entry),
        )
        return True

    def _apply_move(self, entry: Entry, target: str) -> bool:
        """ينقل صورة إلى تصنيف ويقول ما جرى، ويعيد True إذا نُقلت.

        الحوار كان يستدعي النقل بلا حماية: الحوار يُغلق، ثم يرفع النقل
        استثناءً في سطر لا يقرأه أحد، فلا رسالة ولا تفسير والصورة باقية في
        مكانها. وهذا أسوأ من رسالة فشل، لأنه يبدو نجاحاً. ونقل إلى التصنيف
        الذي هي فيه ليس نقلاً، فلا يُقال «نُقلت».
        """
        # اسم الملف قد يتغيّر إن كان في التصنيف ملف بالاسم نفسه (يُزاد عدّاد)،
        # والاسم المعروض لا يتغيّر: فيُقارن اسم الملف لا المسار - المسار
        # يتغيّر في كل نقل لأن التصنيف جزء منه، فالمقارنة به تقول «تغيّر الاسم»
        # عن كل نقل.
        # القراءتان قبل الكتابة محروستان معها: فشل قراءة الفهرس (فهرس مقفل،
        # أو ملف لا يُقرأ) يخرج من المعالج والحوار أُغلق قبل النداء، فلا يبقى
        # أثر — قيس (07:14) على ``folder_of`` و``identical_photo_in``.
        try:
            current = self.library.folder_of(entry.rel_path) or ""
            if (target or "") == current:
                self._toast("الصورة في هذا التصنيف أصلاً")
                return False
            # الصورة نفسها موجودة في الهدف: نقلها يُنشئ نسخة ثانية على القرص،
            # فلا يُقال «نُقلت» ولا تُنسخ. الاسمُ اسمان: الصورة والملف الموجود.
            twin = self.library.identical_photo_in(entry, target)
            # مجلد الهدف قد يكون ذهب من القرص (حذفه المستخدم من خارج البرنامج)،
            # والنقل يُعيد إنشاءه. فمن حذف تصنيفاً يجده عاد بلا كلمة — قيس
            # (12:20): ``dir_recreated=True`` والرسالة لا تذكر شيئاً.
            # ولا يُقال «أُعيد» عن تصنيف لا يعرفه الفهرس أصلاً: ذاك مجلد جديد
            # يُنشأ أول مرة، لا مجلد ذهب. الشرط الثاني يفصل الحالين.
            target_was_gone = (
                bool(target)
                and target in self.library.categories()
                and not (self.library.data_dir / target).is_dir()
            )
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("النقل إلى تصنيف", exc, photo_label(entry)))
            return False
        if twin is not None:
            self._toast(
                f"«{entry.name}» نفسها موجودة في «{target or 'الجذر'}»:"
                f" لم تُنقل، والملف الموجود {isolate_ltr(Path(twin).name)}"
            )
            return False
        before = entry.rel_path
        try:
            self.library.move_to_category(entry, target)
        except Exception as exc:
            self._error(failure_text("النقل إلى تصنيف", exc, photo_label(entry)))
            return False
        self.show_detail(entry)
        # الهدف بالاسم: "التصنيف الجديد" لا تقول أين ذهبت الصورة، وقد يكون
        # اختيار القائمة قد انزلق إلى تصنيف آخر.
        said = (
            f"نُقلت الصورة إلى «{target}»"
            if target
            else "نُقلت الصورة إلى الجذر، بلا تصنيف"
        )
        if Path(entry.rel_path).name != Path(before).name:
            said += (
                f" باسم {isolate_ltr(Path(entry.rel_path).name)}"
                f" لأن الاسم {isolate_ltr(Path(before).name)} كان مشغولاً بملف آخر"
            )
        if target_was_gone:
            said += (
                f"، وأُعيد مجلد التصنيف «{target}» لأنه كان قد ذهب من القرص"
                " — احذفه من جديد إن كنت تريده محذوفاً"
            )
        self._toast(said)
        return True

    def _move_dialog(self, entry: Entry) -> None:
        """باب حوار النقل محروس: بناؤه يقرأ الفهرس في موضعين.

        قيس (14:29): ``folder_of`` و``categories`` تُقرأ قبل أن يُبنى الحوار؛
        فإن كان الفهرس مشغولاً خرج الاستثناء من المعالج، فزرّ «نقل» لا يفتح
        شيئاً ولا يقول لماذا — وهي الحالة نفسها التي حُرس فيها حوار السلة.
        """
        try:
            self._build_move_dialog(entry)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار النقل", exc, photo_label(entry)))

    def _build_move_dialog(self, entry: Entry) -> None:
        if not file_is_there(entry):
            # النقل ينقل ملفاً؛ وملفها غائب فلا حوار يُفتح لاختيار تصنيف
            # لصورة ليست هناك. نفس الجملة التي تقولها البطاقة.
            self._error(gone_action_text("النقل", entry))
            return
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
            self.close_dialog()
            self._apply_move(entry, dropdown.value or "")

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
                ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                ft.FilledButton("نقل", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.open_dialog(dialog)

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
        pending = self.library.colour_of(entry.rel_path) is None
        found = (
            []
            if pending
            else self.library.similar_by_colour(
                entry.rel_path, threshold=threshold, limit=12
            )
        )
        return [
            ft.Divider(height=1, color=BORDER),
            *colour_list.colour_panel(
                self._colour_items(found),
                threshold=threshold,
                on_open=self._open_colour_item,
                on_threshold=self._set_colour_threshold,
                pending=pending,
            ),
        ]

    def _colour_items(self, found: list[tuple[str, float]]) -> list[colour_list.ColourItem]:
        """يحوّل ما أعاده البحث إلى ما يُعرض: الاسم والمصغرة والمسافة."""
        return [
            colour_list.ColourItem(member, other.name, picture_source(other), distance)
            for member, distance in found
            for other in [self.library.entries.get(member)]
            if other is not None
        ]

    def _open_colour_item(self, rel_path: str) -> None:
        """نقرة على صورة في قائمة الألوان: القراءة محروسة، والزرّ يقول سببه.

        قيس (14:29): ``entries.get`` يقرأ الفهرس قبل أي بناء، وإن كان مشغولاً
        خرج الاستثناء من المعالج فالنقرة لا تفتح شيئاً ولا تقول لماذا.
        """
        try:
            other = self.library.entries.get(rel_path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح الصورة من قائمة الألوان", exc))
            return
        if other is not None:
            self.show_detail(other)

    def _set_colour_threshold(self, value: float) -> None:
        """الحد يراه المستخدم ويغيّره: الرقم ليس قراري أنا.

        التغيير هنا مؤقت ويُنسى حين يُغيَّر الإعداد، ولا يُكتب في الإعداد: رقم
        كل الصور يُغيَّر من مكان واحد يقوله للمستخدم إنه رقم كل الصور.
        """
        self._threshold_override = float(value)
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
                            # العضو الذي ذهب ملفه: البطاقة في الشبكة تقولها،
                            # وهذه الشريحة كانت تعرض اسماً وتاريخاً وصورة
                            # مصغّرة كأنها موجودة. يُقال هنا أيضاً.
                            ft.Text(
                                GONE_FILE,
                                size=9,
                                color=DANGER,
                                visible=not file_is_there(other),
                            ),
                            # والعضو الذي في السلة: ملفه موجود (في Trash) فالشرط
                            # السابق لا يراه، والشريحة تبدو كصورة حيّة. قيس
                            # (16:09): صورتان مرتبطتان، إحداهما في السلة،
                            # فالشاشة تقول «مرتبطة (2)» وفيها شريحتان، ولا كلمة
                            # تقول إن إحداهما في السلة.
                            ft.Text(
                                "في السلة",
                                size=9,
                                color=MUTED,
                                visible=other.status == "trashed",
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
        pending = self.library.colour_of(entry.rel_path) is None
        found = (
            []
            if pending
            else self.library.similar_by_colour(
                entry.rel_path, threshold=threshold, limit=8
            )
        )
        items = self._colour_items(found)
        # بلا بصمة لا يعني «لا شيء يشبهها»: يعني أن المقارنة لم تحدث بعد.
        # إخفاء القسم كله كان يُقرأ «لا يوجد»، وهو كلام عن صورة لم تُقَس.
        if not items and not pending:
            return []
        note = (
            "للعلم فقط: لا مربع اختيار هنا، والربط يبقى لما تختاره أنت.\n"
            + colour_list.COLOUR_MEANING
        )
        return [
            ft.Container(
                bgcolor="#F1F5F9",
                border_radius=12,
                padding=10,
                content=ft.Column(
                    colour_list.colour_panel(
                        items,
                        threshold=threshold,
                        on_open=self._open_colour_item,
                        pending=pending,
                        slider=False,
                        wrap=True,
                        icon_size=14,
                        title_size=11,
                        note=note,
                    ),
                    spacing=6,
                    tight=True,
                ),
            )
        ]

    def _open_link_dialog(self, entry: Entry) -> None:
        """باب حوار الربط محروس: بناؤه يقرأ الفهرس في ثلاثة مواضع.

        قيس (14:29): ``duplicate_group_of``، ثم ``_similar_in_link``، ثم
        ``all_entries`` في ``rebuild`` الأخير؛ وأي واحدة تفشل كانت تُخرج
        الاستثناء من المعالج، فزرّ «ربط» لا يفتح شيئاً ولا يقول لماذا.
        """
        try:
            self._build_link_dialog(entry)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار الربط", exc, photo_label(entry)))

    def _build_link_dialog(self, entry: Entry) -> None:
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
            try:
                every = self.library.all_entries()
            except (OSError, ValueError, sqlite3.Error) as exc:
                # rebuild يُنادى بعد فتح الحوار أيضاً (on_change)، فالحارس هنا
                # لا عند الباب وحده: فشل القراءة يُقال في سطر الحوار، ولا
                # يُغلق ما اختاره المستخدم.
                error_text.value = failure_text("قراءة الصور للربط", exc)
                if _event is not None:
                    error_text.update()
                return
            for other in every:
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
            except (OSError, sqlite3.Error) as exc:
                # فشل الفهرس كان يخرج من المعالج والحوار يبقى مفتوحاً بلا كلمة:
                # نقرة «ربط» لا يقع لها أثر ولا سبب (قيس 09:47). يُقال في سطر
                # الحوار نفسه، فلا يُغلق ما اختاره المستخدم.
                error_text.value = failure_text("ربط الصور كتكرارات", exc)
                error_text.update()
                return
            self.close_dialog()
            self.show_detail(entry)
            self._toast(
                f"تم ربط {photo_count(len(members), accusative=True)} كتكرارات"
            )

        self.open_dialog(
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
                        on_click=lambda _event: self.close_dialog(),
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
