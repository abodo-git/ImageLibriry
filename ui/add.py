"""شاشة إضافة صورة جديدة."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import flet as ft

from core import (
    DATE_SOURCE_MTIME,
    DATE_SOURCE_USER,
    default_name,
    describe_io_error,
    has_time_of_day,
    parse_datetime_text,
)
from ui.base import ScreenBase, failure_text
from ui.theme import (
    BORDER,
    CARD,
    MUTED,
    TEXT,
)


class AddScreen(ScreenBase):
    """شاشة إضافة صورة جديدة."""

    def show_add_form(
        self, source: Path, date: datetime, date_source: str
    ) -> None:
        """يفتح نموذج الإضافة، ويقول سبب تعذّر ذلك بدل زرّ بلا أثر.

        النموذج يقرأ الفهرس (التصنيفات، والاسم المقترح)، وأي فشل قراءة كان
        يخرج من المعالج ولا يفتح شيئاً ولا يقول لماذا — قيس (08:56) على
        ``categories``: الاستثناء خرج، ولم تُقل كلمة (``said=[]``)، فالصورة
        التي أُضيفت للتوّ لا تجد نموذجاً ولا سبباً.
        """
        try:
            self._show_add_form(source, date, date_source)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح نموذج الإضافة", exc))

    def _show_add_form(
        self, source: Path, date: datetime, date_source: str
    ) -> None:
        """جسم النموذج: ``show_add_form`` هو الباب المحروس عليه.

        و``date_source`` ما عرفه المنادي عن مصدر التاريخ المقترح. فإن عدّل
        المستخدم الحقل صار المصدر ``user``، وإن قبله بقي كما هو. وكانت الصورة
        تُسجَّل «مقروءاً من الاسم» دائماً، واسمها يكتبه البرنامج من ذلك التاريخ
        نفسه - ادّعاء دائري عن مصدر لم يأتِ منه التاريخ.
        """
        self.pending_source = source

        name_field = ft.TextField(
            label="اسم الصورة",
            value=default_name(source, date),
            border=self._input_border(),
            filled=True,
            fill_color=CARD,
        )
        # وقت الملف بديل لا وقت تصوير: يُعرض يومه وحده، فلا يُملأ حقل الوقت
        # بساعة لم يقرأها البرنامج.
        prefill = (
            date.strftime("%Y-%m-%d")
            if date_source == DATE_SOURCE_MTIME
            else date.strftime("%Y-%m-%d %H:%M:%S")
        )
        date_field = ft.TextField(
            label="التاريخ والوقت",
            hint_text="YYYY-MM-DD HH:MM:SS",
            value=prefill,
            text_align=ft.TextAlign.LEFT,
            border=self._input_border(),
            filled=True,
            fill_color=CARD,
        )
        category_field = ft.Dropdown(
            label="التصنيف",
            value=("__date__" if self.active_category is None else self.active_category),
            options=[
                ft.DropdownOption(key="__date__", text="مجلد التاريخ (افتراضي)"),
                ft.DropdownOption(key="", text="بدون تصنيف (الجذر)"),
                *[
                    ft.DropdownOption(key=category, text=category)
                    for category in self.library.categories()
                    if category
                ],
            ],
            border=self._input_border(),
        )

        crop_now = ft.Checkbox(label="قص المصغرة الآن", value=False)

        def cancel(_event) -> None:
            self.show_library()

        def save(_event) -> None:
            typed = (date_field.value or "").strip()
            parsed = parse_datetime_text(typed)
            if parsed is None:
                date_field.error = "صيغة غير صحيحة، استخدم YYYY-MM-DD HH:MM:SS"
                date_field.update()
                return
            try:
                entry = self.library.add_image(
                    source,
                    name_field.value or "",
                    parsed,
                    category=(
                        None
                        if category_field.value == "__date__"
                        else category_field.value
                    ),
                    # بلا ساعة في النص لا ندّعي ساعة: البطاقة تعرض التاريخ وحده
                    time_known=has_time_of_day(typed),
                    # ما في الحقل الآن: ما اقترحه البرنامج، أو ما كتبه المستخدم.
                    date_source=date_source if typed == prefill else DATE_SOURCE_USER,
                )
            except (OSError, ValueError, sqlite3.Error) as error:
                # الزرّ كان يرفع من معالج الحدث: لا كلمة، ولا شيء يقع، فيبدو
                # معطّلاً — والنافذة بلا console لا يُقرأ فيها أثر الخطأ. السبب
                # يُقال، ويبقى النموذج بما كتبه المستخدم ليصلح ويعيد.
                # والثلاثة معاً: قرص، واسم، وفهرس مقفل — وترك ``sqlite3.Error``
                # خارج القائمة هو ما جعل هذا الزرّ يرفع مرة أخرى في الاختبار.
                self._error(failure_text("إضافة الصورة", error, source.name))
                return
            # مصغرة تلقائية من منتصف الصورة، ثم القص إن طلبه المستخدم الآن
            thumb_error = ""
            try:
                self.library.ensure_thumbnail(entry)
            except (OSError, ValueError, sqlite3.Error) as error:
                # الفشل كان يُبتلع: صورة بلا مصغرة، ولا تحذير في المكتبة
                # يعرف بها. يُسجَّل كما يسجّله عامل المصغرات، ويُقال حينها.
                #
                # والتسجيل نفسه يكتب في الفهرس، فقفل الفهرس هنا كان يخرج من
                # معالج الفشل: لا كلمة عن المصغرة، ولا سطر في المكتبة. قيس
                # (14:53): ``record_thumb_failure`` كان النداء الوحيد في ``ui/``
                # داخل ``except`` بلا حارس. فيُقال السبب الأصلي، ويُقال إن
                # السطر لم يُكتب، بدل أن يُسكت الاثنان.
                thumb_error = describe_io_error(error)
                try:
                    self.library.record_thumb_failure(entry.rel_path, str(error))
                except (OSError, ValueError, sqlite3.Error) as record_error:
                    thumb_error = (
                        f"{thumb_error} (ولم يُسجَّل في سجل المصغرات: "
                        f"{describe_io_error(record_error)})"
                    )
            if crop_now.value:
                self.open_single_crop(entry, return_to_detail=False)
                return
            self.show_library()
            if thumb_error:
                self._error(
                    f"أُضيفت الصورة، وتعذّرت مصغرتها: {thumb_error}."
                    " الصورة سليمة في مكانها؛ أعد المحاولة من شاشة التفاصيل."
                )
                return
            self._toast("تمت إضافة الصورة. يمكنك قص المصغرة من شاشة التفاصيل.")

        self.root.content = self._scrolling_shell(
            self._back_row("إضافة صورة", cancel),
            ft.Container(
                bgcolor=CARD,
                border_radius=18,
                border=ft.Border.all(1, BORDER),
                padding=ft.Padding.all(16),
                content=ft.Row(
                    [
                        ft.Container(
                            expand=3,
                            height=340,
                            border_radius=12,
                            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                            bgcolor="#0B1220",
                            content=ft.Image(
                                src=str(source),
                                fit=ft.BoxFit.CONTAIN,
                                expand=True,
                            ),
                        ),
                        ft.Column(
                            [
                                ft.Text(
                                    "بيانات الصورة",
                                    size=16,
                                    weight=ft.FontWeight.BOLD,
                                    color=TEXT,
                                ),
                                name_field,
                                date_field,
                                category_field,
                                crop_now,
                                ft.Text(
                                    "يُستخرج التاريخ تلقائياً من اسم الملف إن أمكن.",
                                    size=11,
                                    color=MUTED,
                                ),
                                ft.Row(
                                    [
                                        ft.FilledButton(
                                            "حفظ ومتابعة",
                                            icon=ft.Icons.CHECK,
                                            on_click=save,
                                            style=self._button_style(),
                                        ),
                                        ft.OutlinedButton(
                                            "إلغاء",
                                            on_click=cancel,
                                            style=self._outline_style(),
                                        ),
                                    ],
                                    wrap=True,
                                    spacing=10,
                                ),
                            ],
                            expand=2,
                            spacing=14,
                        ),
                    ],
                    spacing=18,
                ),
            ),
        )
        self.page.update()

    # ------------------------------------------------------------------
    # شاشة التفاصيل
    # ------------------------------------------------------------------
