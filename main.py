"""مكتبة الصور — تطبيق Flet بسيط للبحث عن الصور واستعراضها.

التشغيل:
    uv run flet run main.py
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import flet as ft
from PIL import Image, ImageOps

from core import (
    Entry,
    Library,
    default_name,
    format_date_ltr,
    parse_datetime_text,
    parse_timestamp,
)

# ---------------------------------------------------------------------------
# ألوان الواجهة
# ---------------------------------------------------------------------------

BG = "#F4F6FB"
CARD = "#FFFFFF"
BORDER = "#E2E8F0"
TEXT = "#0F172A"
MUTED = "#64748B"
PRIMARY = "#2563EB"
PRIMARY_DARK = "#1D4ED8"
HEADER_FROM = "#0F172A"
HEADER_TO = "#1E3A8A"
ACCENT = "#F59E0B"
DANGER = "#DC2626"

# أقصى حجم لعرض الصورة في شاشة القص
CROP_MAX_WIDTH = 880

APP_FONT = "Segoe UI"


# ---------------------------------------------------------------------------
# التطبيق
# ---------------------------------------------------------------------------


class ImageLibraryApp:
    """يدير الشاشات الثلاث: المكتبة، التفاصيل، والقص."""

    def __init__(self, page: ft.Page, library: Library | None = None) -> None:
        self.page = page
        self.library = library or Library()
        self.query = ""
        self.current: Entry | None = None
        self.active_category: str | None = None
        self.hide_duplicates = False
        self.return_to_detail = False
        self.pending_source: Path | None = None

        # عناصر شاشة القص
        self._crop_dims: tuple[int, int] = (1, 1)
        self._crop_source: tuple[int, int] = (1, 1)
        self._crop_start: tuple[float, float] = (0.0, 0.0)
        self._selection: list[float] = [0, 0, 1, 1]
        self.crop_rect: ft.Container | None = None
        self.selection_label: ft.Text | None = None

        self._configure_page()

        self.file_picker = ft.FilePicker()

        self.root = ft.Container(expand=True, bgcolor=BG)
        self.page.add(self.root)
        self.show_library()

    # ------------------------------------------------------------------
    # إعداد الصفحة
    # ------------------------------------------------------------------

    def _configure_page(self) -> None:
        page = self.page
        page.title = "مكتبة الصور"
        page.rtl = True
        page.padding = 0
        page.bgcolor = BG
        page.theme_mode = ft.ThemeMode.LIGHT
        page.window.width = 1200
        page.window.height = 850
        page.window.min_width = 920
        page.window.min_height = 640

    def _toast(self, message: str, error: bool = False) -> None:
        self.page.show_dialog(
            ft.SnackBar(
                content=ft.Text(message, color="#FFFFFF"),
                bgcolor=DANGER if error else "#0F172A",
            )
        )

    def _error(self, message: str) -> None:
        self._toast(message, error=True)

    # ------------------------------------------------------------------
    # أدوات بناء مشتركة
    # ------------------------------------------------------------------

    @staticmethod
    def _button_style(
        color: str = PRIMARY, radius: int = 12, text_color: str = "#FFFFFF"
    ) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            bgcolor=color,
            color=text_color,
            shape=ft.RoundedRectangleBorder(radius=radius),
            padding=ft.Padding.symmetric(horizontal=18, vertical=14),
        )

    @staticmethod
    def _outline_style(radius: int = 12) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=radius),
            padding=ft.Padding.symmetric(horizontal=16, vertical=14),
        )

    @staticmethod
    def _input_border(radius: int = 12) -> dict:
        """حدود حقول الإدخال العادية وعند التركيز (بديل الخصائص المهجورة)."""
        return {
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                border_radius=radius, side=ft.BorderSide(1, BORDER)
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                border_radius=radius, side=ft.BorderSide(2, PRIMARY)
            ),
        }

    def _page_shell(
        self, *controls: ft.Control, scroll: bool = False
    ) -> ft.Container:
        """إطار موحّد لكل شاشة، مع تمرير اختياري عند ضيق النافذة."""
        return ft.Container(
            expand=True,
            padding=ft.Padding.all(22),
            content=ft.Column(
                list(controls),
                expand=True,
                spacing=16,
                scroll=ft.ScrollMode.AUTO if scroll else None,
            ),
        )

    def _scrolling_shell(self, *controls: ft.Control) -> ft.Container:
        """إطار قابل للتمرير، مناسب للنماذج والشاشات ذات الارتفاع الثابت."""
        return self._page_shell(*controls, scroll=True)

    def _back_row(self, title: str, on_back, extra: list[ft.Control] | None = None):
        return ft.Row(
            [
                ft.TextButton(
                    "رجوع",
                    icon=ft.Icons.ARROW_FORWARD,
                    on_click=on_back,
                    style=ft.ButtonStyle(color=TEXT),
                ),
                ft.Text(title, size=22, weight=ft.FontWeight.BOLD, color=TEXT),
                ft.Container(expand=True),
                *(extra or []),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    # ------------------------------------------------------------------
    # الشاشة الرئيسية: المكتبة
    # ------------------------------------------------------------------

    def show_library(self) -> None:
        self.current = None

        self.search_field = ft.TextField(
            hint_text="ابحث بالاسم أو التاريخ...",
            prefix_icon=ft.Icons.SEARCH,
            value=self.query,
            expand=True,
            filled=True,
            fill_color=CARD,
            border=self._input_border(14),
            content_padding=ft.Padding.symmetric(horizontal=16, vertical=14),
            on_change=self._on_search,
        )

        self.grid = ft.GridView(
            expand=True,
            max_extent=232,
            spacing=16,
            run_spacing=16,
            child_aspect_ratio=1.12,
            padding=ft.Padding.only(top=4, bottom=24),
        )
        self.count_text = ft.Text("", size=13, color=MUTED)
        self.list_area = ft.Column(expand=True, spacing=0)

        self.root.content = self._page_shell(
            self._build_header(),
            ft.Row(
                [
                    self._build_sidebar(),
                    ft.Column(
                        [
                            ft.Row([self.search_field]),
                            ft.Row(
                                [
                                    self.count_text,
                                    ft.Container(expand=True),
                                    ft.Switch(
                                        label="إخفاء المكرر",
                                        value=self.hide_duplicates,
                                        active_color=PRIMARY,
                                        on_change=self._on_toggle_duplicates,
                                    ),
                                ],
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                            self.list_area,
                        ],
                        expand=True,
                        spacing=12,
                    ),
                ],
                expand=True,
                spacing=16,
                vertical_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )
        self._refresh_list(update=False)
        self.page.update()

    def _build_header(self) -> ft.Control:
        return ft.Container(
            border_radius=20,
            padding=ft.Padding.symmetric(horizontal=24, vertical=20),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_RIGHT,
                end=ft.Alignment.BOTTOM_LEFT,
                colors=[HEADER_FROM, HEADER_TO],
            ),
            content=ft.Row(
                [
                    ft.Column(
                        [
                            ft.Text(
                                "مكتبة الصور",
                                size=26,
                                weight=ft.FontWeight.BOLD,
                                color="#FFFFFF",
                            ),
                            ft.Text(
                                "نظّم صورك في تصنيفات وابحث عنها بسرعة",
                                size=13,
                                color="#CBD5E1",
                            ),
                        ],
                        spacing=2,
                        tight=True,
                    ),
                    ft.Container(expand=True),
                    ft.FilledButton(
                        "إضافة صورة",
                        icon=ft.Icons.ADD,
                        on_click=self._on_add,
                        style=self._button_style(ACCENT, text_color="#1F2937"),
                    ),
                    ft.IconButton(
                        ft.Icons.REFRESH,
                        tooltip="تحديث المكتبة",
                        icon_color="#FFFFFF",
                        on_click=self._on_refresh,
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _build_sidebar(self) -> ft.Control:
        """شريط التصنيفات: الكل + كل مجلدات Data مع عدد الصور."""
        tiles: list[ft.Control] = [
            self._category_tile(
                None,
                "الكل",
                len(self.library.all_entries()),
                ft.Icons.PHOTO_LIBRARY_OUTLINED,
            )
        ]
        for category in self.library.categories():
            tiles.append(
                self._category_tile(
                    category,
                    category or "بدون تصنيف",
                    len(self.library.entries_in(category)),
                    ft.Icons.FOLDER_OUTLINED,
                )
            )

        return ft.Container(
            width=270,
            bgcolor=CARD,
            border_radius=16,
            border=ft.Border.all(1, BORDER),
            padding=ft.Padding.all(10),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(
                                ft.Icons.CATEGORY_OUTLINED, size=18, color=PRIMARY
                            ),
                            ft.Text(
                                "التصنيفات",
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                color=TEXT,
                            ),
                            ft.Container(expand=True),
                            ft.IconButton(
                                ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                                tooltip="تصنيف جديد",
                                icon_size=18,
                                on_click=self._on_create_category,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Divider(height=1, color=BORDER),
                    ft.ListView(expand=True, controls=tiles, spacing=2),
                ],
                expand=True,
                spacing=4,
            ),
        )

    def _category_tile(
        self,
        category: str | None,
        label: str,
        count: int,
        icon: ft.IconData,
    ) -> ft.Control:
        selected = self.active_category == category
        return ft.Container(
            border_radius=10,
            bgcolor="#EFF6FF" if selected else None,
            padding=ft.Padding.symmetric(horizontal=10, vertical=9),
            on_click=lambda _event, value=category: self._select_category(value),
            content=ft.Row(
                [
                    ft.Icon(
                        icon,
                        size=17,
                        color=PRIMARY if selected else "#94A3B8",
                    ),
                    ft.Text(
                        label,
                        size=13,
                        expand=True,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        color=PRIMARY if selected else TEXT,
                        weight=ft.FontWeight.W_600 if selected else None,
                    ),
                    ft.Text(str(count), size=11, color=MUTED),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _select_category(self, category: str | None) -> None:
        self.active_category = category
        self.show_library()

    def _scope_label(self) -> str:
        if self.active_category is None:
            return "الكل"
        return self.active_category or "بدون تصنيف"

    def _on_create_category(self, _event) -> None:
        field = ft.TextField(
            label="اسم التصنيف",
            hint_text="مثال: طبيعة أو طبيعة/جبال",
            autofocus=True,
            border=self._input_border(),
        )

        def save(_event) -> None:
            try:
                category = self.library.create_category(field.value or "")
            except ValueError as exc:
                field.error = str(exc)
                field.update()
                return
            self.page.pop_dialog()
            self.active_category = category
            self.show_library()
            self._toast(f"تم إنشاء التصنيف «{category}»")

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("تصنيف جديد"),
                content=field,
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        on_click=lambda _event: self.page.pop_dialog(),
                    ),
                    ft.FilledButton("إنشاء", on_click=save),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _on_search(self, event: ft.Event[ft.TextField]) -> None:
        self.query = event.control.value or ""
        self._refresh_list(update=True)

    def _on_toggle_duplicates(self, event) -> None:
        self.hide_duplicates = bool(event.control.value)
        self._refresh_list(update=True)

    def _refresh_list(self, update: bool = True) -> None:
        entries = self.library.search(self.query, self.active_category)
        if self.hide_duplicates:
            entries = self.library.without_duplicates(entries)
        self.grid.controls = [self._card(entry) for entry in entries]
        self.list_area.controls = (
            [self.grid] if entries else [self._empty_state()]
        )
        scope = self._scope_label()
        suffix = " · بدون المكرر" if self.hide_duplicates else ""
        if self.query.strip():
            self.count_text.value = f"{len(entries)} نتيجة في «{scope}»{suffix}"
        else:
            self.count_text.value = f"{len(entries)} صورة في «{scope}»{suffix}"
        if update:
            self.list_area.update()
            self.count_text.update()

    def _empty_state(self) -> ft.Control:
        category_empty = (
            self.active_category is not None
            and not self.library.search("", self.active_category)
        )
        if self.query.strip():
            title = "لا توجد نتائج مطابقة"
            subtitle = "جرّب كلمة بحث أخرى أو امسح خانة البحث."
            show_add = False
        elif category_empty:
            title = "لا توجد صور في هذا التصنيف"
            subtitle = "أضف صورة إلى هذا التصنيف أو اختر تصنيفاً آخر."
            show_add = True
        elif not self.library.all_entries():
            title = "لا توجد صور بعد"
            subtitle = "أضف أول صورة إلى مكتبتك، وستظهر هنا."
            show_add = True
        else:
            title = "لا توجد نتائج مطابقة"
            subtitle = "جرّب كلمة بحث أخرى أو امسح خانة البحث."
            show_add = False

        children: list[ft.Control] = [
            ft.Icon(ft.Icons.PHOTO_LIBRARY_OUTLINED, size=56, color="#CBD5E1"),
            ft.Text(title, size=18, weight=ft.FontWeight.BOLD, color=TEXT),
            ft.Text(subtitle, size=13, color=MUTED),
        ]
        if show_add:
            children.append(
                ft.FilledButton(
                    "إضافة صورة",
                    icon=ft.Icons.ADD,
                    on_click=self._on_add,
                    style=self._button_style(),
                )
            )
        return ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                children,
                spacing=10,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _card(self, entry: Entry) -> ft.Control:
        source = (
            str(entry.thumb_path) if entry.has_thumbnail else str(entry.path)
        )
        media: ft.Control = ft.Container(
            height=140,
            image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
        )
        overlays: list[ft.Control] = []
        group = self.library.duplicate_group_of(entry.rel_path)
        if group:
            overlays.append(
                ft.Container(
                    left=8,
                    top=8,
                    bgcolor="#1E293B",
                    border_radius=8,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                    content=ft.Row(
                        [
                            ft.Icon(
                                ft.Icons.CONTENT_COPY_OUTLINED,
                                size=12,
                                color="#FFFFFF",
                            ),
                            ft.Text(
                                f"×{len(group)}", size=10, color="#FFFFFF"
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                )
            )
        if not entry.has_thumbnail:
            overlays.append(
                ft.Container(
                    right=8,
                    bottom=8,
                    bgcolor="#FEF3C7",
                    border_radius=8,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.CROP, size=12, color="#92400E"),
                            ft.Text("بدون مصغرة", size=10, color="#92400E"),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                )
            )
        if overlays:
            media = ft.Stack([media, *overlays])

        return ft.Container(
            bgcolor=CARD,
            border_radius=16,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            border=ft.Border.all(1, BORDER),
            shadow=ft.BoxShadow(
                blur_radius=10,
                color="#0F172A14",
                offset=ft.Offset(0, 3),
            ),
            on_click=lambda _event, item=entry: self.show_detail(item),
            content=ft.Column(
                [
                    media,
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                        content=ft.Column(
                            [
                                ft.Text(
                                    entry.name,
                                    size=14,
                                    weight=ft.FontWeight.W_600,
                                    color=TEXT,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    format_date_ltr(entry.date),
                                    size=11,
                                    color=MUTED,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                            spacing=2,
                            tight=True,
                        ),
                    ),
                ],
                spacing=0,
            ),
        )

    def _on_refresh(self, _event) -> None:
        added = self.library.scan()
        self.show_library()
        if added:
            self._toast(f"تم التحديث: أضيفت {added} صورة جديدة")
        else:
            self._toast("تم تحديث المكتبة")

    # ------------------------------------------------------------------
    # إضافة صورة
    # ------------------------------------------------------------------

    async def _on_add(self, _event) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="اختر صورة",
                file_type=ft.FilePickerFileType.IMAGE,
                allow_multiple=False,
            )
        except Exception as exc:  # pragma: no cover - يعتمد على البيئة
            self._error(f"تعذر فتح منتقي الملفات: {exc}")
            return

        if not files:
            return

        picked = files[0]
        if not picked.path:
            self._error("لم يصل مسار الملف. هذه الميزة تعمل في نسخة سطح المكتب.")
            return

        source = Path(picked.path)
        date = parse_timestamp(source.stem)
        if date is None:
            date = datetime.fromtimestamp(source.stat().st_mtime)
        self.show_add_form(source, date)

    def show_add_form(self, source: Path, date: datetime) -> None:
        self.pending_source = source

        name_field = ft.TextField(
            label="اسم الصورة",
            value=default_name(source, date),
            border=self._input_border(),
            filled=True,
            fill_color=CARD,
        )
        date_field = ft.TextField(
            label="التاريخ والوقت",
            hint_text="YYYY-MM-DD HH:MM:SS",
            value=date.strftime("%Y-%m-%d %H:%M:%S"),
            text_align=ft.TextAlign.LEFT,
            border=self._input_border(),
            filled=True,
            fill_color=CARD,
        )
        category_field = ft.Dropdown(
            label="التصنيف",
            value=(
                "__date__"
                if self.active_category is None
                else self.active_category
            ),
            options=[
                ft.DropdownOption(
                    key="__date__", text="مجلد التاريخ (افتراضي)"
                ),
                ft.DropdownOption(key="", text="بدون تصنيف (الجذر)"),
                *[
                    ft.DropdownOption(key=category, text=category)
                    for category in self.library.categories()
                    if category
                ],
            ],
            border=self._input_border(),
        )

        def cancel(_event) -> None:
            self.show_library()

        def save(_event) -> None:
            parsed = parse_datetime_text(date_field.value or "")
            if parsed is None:
                date_field.error = "صيغة غير صحيحة، استخدم YYYY-MM-DD HH:MM:SS"
                date_field.update()
                return
            entry = self.library.add_image(
                source,
                name_field.value or "",
                parsed,
                category=(
                    None
                    if category_field.value == "__date__"
                    else category_field.value
                ),
            )
            self.show_crop(
                entry,
                return_to_detail=False,
                flash="تمت إضافة الصورة. حدّد الآن المنطقة المصغرة.",
            )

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
                                        format_date_ltr(entry.date),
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
                                        + (
                                            self.library.folder_of(
                                                entry.rel_path
                                            )
                                            or "بدون تصنيف"
                                        ),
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
                                "حذف",
                                icon=ft.Icons.DELETE_OUTLINE,
                                on_click=delete,
                                style=ft.ButtonStyle(
                                    color=DANGER,
                                    shape=ft.RoundedRectangleBorder(radius=12),
                                    padding=ft.Padding.symmetric(
                                        horizontal=16, vertical=14
                                    ),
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

        self.root.content = self._page_shell(
            self._back_row("تفاصيل الصورة", back),
            ft.Container(
                expand=True,
                bgcolor="#0B1220",
                border_radius=18,
                padding=8,
                alignment=ft.Alignment.CENTER,
                content=ft.Image(
                    src=str(entry.path),
                    fit=ft.BoxFit.CONTAIN,
                    expand=True,
                    error_content=ft.Icon(
                        ft.Icons.IMAGE_OUTLINED, size=48, color="#475569"
                    ),
                ),
            ),
            info,
        )
        self.page.update()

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

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("إعادة تسمية الصورة"),
            content=field,
            actions=[
                ft.TextButton(
                    "إلغاء", on_click=lambda _event: self.page.pop_dialog()
                ),
                ft.FilledButton("حفظ", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _delete_dialog(self, entry: Entry) -> None:
        delete_file = ft.Checkbox(
            label="حذف ملف الصورة من القرص أيضاً", value=False
        )

        def confirm(_event) -> None:
            self.page.pop_dialog()
            self.library.remove(entry, delete_file=bool(delete_file.value))
            self.show_library()
            self._toast("تم حذف الصورة")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("حذف الصورة"),
            content=ft.Column(
                [
                    ft.Text(f'هل تريد حذف "{entry.name}" من المكتبة؟'),
                    delete_file,
                ],
                tight=True,
                spacing=12,
            ),
            actions=[
                ft.TextButton(
                    "إلغاء", on_click=lambda _event: self.page.pop_dialog()
                ),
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
        categories = [""] + [
            category for category in self.library.categories() if category
        ]
        dropdown = ft.Dropdown(
            label="التصنيف الجديد",
            value=current,
            options=[
                ft.DropdownOption(
                    key=value, text=value or "بدون تصنيف (الجذر)"
                )
                for value in categories
            ],
            border=self._input_border(),
        )

        def save(_event) -> None:
            target = dropdown.value or ""
            self.page.pop_dialog()
            self.library.move_to_category(entry, target)
            self.show_detail(entry)
            self._toast("تم نقل الصورة إلى التصنيف الجديد")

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
                ft.TextButton(
                    "إلغاء", on_click=lambda _event: self.page.pop_dialog()
                ),
                ft.FilledButton("نقل", on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _duplicate_chip(self, other: Entry) -> ft.Control:
        source = (
            str(other.thumb_path) if other.has_thumbnail else str(other.path)
        )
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
                        image=ft.DecorationImage(
                            src=source, fit=ft.BoxFit.COVER
                        ),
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
                                format_date_ltr(other.date),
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
        checked: set[str] = {
            member for member in group if member != entry.rel_path
        }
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
                haystack = (
                    f"{other.name} {other.date:%Y-%m-%d} {other.rel_path}"
                ).lower()
                if query and query not in haystack:
                    continue

                checkbox = ft.Checkbox(
                    value=other.rel_path in checked,
                    on_change=lambda event, rel=other.rel_path: (
                        checked.add(rel)
                        if event.control.value
                        else checked.discard(rel)
                    ),
                )
                source = (
                    str(other.thumb_path)
                    if other.has_thumbnail
                    else str(other.path)
                )
                rows.append(
                    ft.Row(
                        [
                            checkbox,
                            ft.Container(
                                width=44,
                                height=44,
                                border_radius=8,
                                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                                image=ft.DecorationImage(
                                    src=source, fit=ft.BoxFit.COVER
                                ),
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
                                        format_date_ltr(other.date)
                                        + " · "
                                        + (
                                            self.library.folder_of(
                                                other.rel_path
                                            )
                                            or "بدون تصنيف"
                                        ),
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
                rows.append(
                    ft.Text("لا توجد صور أخرى مطابقة.", size=12, color=MUTED)
                )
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
            self._toast("تم ربط الصور كتكرارات")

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

    def show_crop(
        self, entry: Entry, return_to_detail: bool, flash: str | None = None
    ) -> None:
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


def main(page: ft.Page) -> None:
    ImageLibraryApp(page)


if __name__ == "__main__":
    ft.run(main)
