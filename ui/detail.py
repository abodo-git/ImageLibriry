"""شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

from __future__ import annotations

from pathlib import Path

import flet as ft

import core
from core import (
    Entry,
    format_date_ltr,
    photo_count,
)
from ui.base import ScreenBase, failure_text
from ui.theme import (
    BORDER,
    CARD,
    DANGER,
    MUTED,
    TEXT,
)


class DetailScreen(ScreenBase):
    """شاشة التفاصيل وما يفتح منها: التسمية، الحذف، النقل، وربط التكرار."""

    def show_detail(self, entry: Entry) -> None:
        self.current = entry

        def back(_event) -> None:
            self.show_library()

        def crop(_event) -> None:
            self.show_crop(entry, return_to_detail=True)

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
            ft.Container(
                expand=True,
                bgcolor="#0B1220",
                border_radius=18,
                padding=8,
                alignment=ft.Alignment.CENTER,
                content=ft.Image(
                    src=preview_src,
                    fit=ft.BoxFit.CONTAIN,
                    expand=True,
                    error_content=ft.Icon(ft.Icons.IMAGE_OUTLINED, size=48, color="#475569"),
                ),
            ),
            *note,
            info,
        )
        self.page.update()
        if building:
            self._build_preview_in_background(entry)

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

    def _duplicate_chip(self, other: Entry) -> ft.Control:
        source = str(other.thumb_path) if other.has_thumbnail else str(other.path)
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
                source = str(other.thumb_path) if other.has_thumbnail else str(other.path)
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
