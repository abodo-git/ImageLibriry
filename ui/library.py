"""شاشة المكتبة: الشبكة المترقّمة، البحث، الشريط الجانبي، والبطاقات."""

from __future__ import annotations

import contextlib
import threading
from datetime import datetime
from pathlib import Path

import flet as ft

from core import (
    Entry,
    format_date_ltr,
    parse_timestamp,
)
from ui.base import ScreenBase
from ui.theme import (
    ACCENT,
    BORDER,
    CARD,
    DANGER,
    HEADER_FROM,
    HEADER_TO,
    MUTED,
    PAGE_SIZE,
    PRIMARY,
    SEARCH_DELAY_MS,
    TEXT,
)

# ارتفاع شرح البطاقة: سطران (الاسم والتاريخ) مع الحشو والفراغ بينهما.
# ثابت لأن خلية الشبكة ثابتة الارتفاع، والمصغرة هي التي تتمدد لتملأ الباقي،
# فلا يدفع الشرحُ الحدَّ السفلي للبطاقة ولا يُقص سطره الثاني.
CARD_CAPTION_HEIGHT = 62


class LibraryScreen(ScreenBase):
    """شاشة المكتبة: الشبكة المترقّمة، البحث، الشريط الجانبي، والبطاقات."""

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
            on_scroll=self._on_grid_scroll,
            scroll_interval=120,
        )
        self.count_text = ft.Text("", size=13, color=MUTED)
        self.list_area = ft.Column(expand=True, spacing=0)

        summary = self.library.summary_counts()
        self.root.content = self._page_shell(
            self._build_header(),
            *self._build_alerts(summary),
            ft.Row(
                [
                    self._build_sidebar(summary),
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

    def _build_alerts(self, summary: dict[str, int] | None = None) -> list[ft.Control]:
        """تحذيرات البيانات: مجلد غير متاح، ملفات مفقودة، أو نتيجة ترقية."""
        alerts: list[ft.Control] = []
        if summary is None:
            summary = self.library.summary_counts()
        if not self.library.data_available:
            alerts.append(
                self._alert(
                    f"مجلد البيانات غير موجود أو غير قابل للقراءة: "
                    f"{self.library.data_dir} — لم يُحذف أي شيء من الفهرس.",
                    bgcolor="#FEF2F2",
                    color="#991B1B",
                    icon=ft.Icons.FOLDER_OFF_OUTLINED,
                    action=ft.TextButton(
                        "إنشاء أو اختيار مجلد",
                        icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                        on_click=lambda _event: self.open_library_dialog(),
                        style=ft.ButtonStyle(color="#991B1B"),
                    ),
                )
            )
        else:
            missing = summary["missing"]
            if missing:
                alerts.append(
                    self._alert(
                        f"{missing} صورة ملفاتها مفقودة من Data، واسمها وتاريخها وقصّتها محفوظة.",
                        bgcolor="#FFFBEB",
                        color="#92400E",
                        icon=ft.Icons.FILE_PRESENT_OUTLINED,
                    )
                )
        pending_thumbs = summary["pending"]
        if pending_thumbs and summary["ok"]:
            alerts.append(
                self._alert(
                    f"جاري تجهيز المصغرات: بقي {pending_thumbs} صورة.",
                    bgcolor="#F1F5F9",
                    color="#334155",
                    icon=ft.Icons.AUTO_AWESOME_OUTLINED,
                )
            )
        for notice in self.library.notices:
            alerts.append(
                self._alert(
                    notice,
                    bgcolor="#EFF6FF",
                    color="#1E3A8A",
                    icon=ft.Icons.INFO_OUTLINE,
                )
            )
        self.library.notices.clear()
        return alerts

    @staticmethod
    def _alert(
        message: str,
        *,
        bgcolor: str,
        color: str,
        icon: ft.IconData,
        action: ft.Control | None = None,
    ) -> ft.Control:
        row: list[ft.Control] = [
            ft.Icon(icon, size=18, color=color),
            ft.Text(message, size=12, color=color, expand=True),
        ]
        if action is not None:
            row.append(action)
        return ft.Container(
            bgcolor=bgcolor,
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            content=ft.Row(
                row,
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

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
                    ft.TextButton(
                        "تحديد",
                        icon=ft.Icons.CHECKLIST,
                        on_click=self._on_toggle_select_mode,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.OutlinedButton(
                        "إضافة مجلد",
                        icon=ft.Icons.FOLDER_OPEN_OUTLINED,
                        on_click=self.open_import_dialog,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.FilledButton(
                        "إضافة صورة",
                        icon=ft.Icons.ADD,
                        on_click=self._on_add,
                        style=self._button_style(ACCENT, text_color="#1F2937"),
                    ),
                    ft.IconButton(
                        ft.Icons.SETTINGS_OUTLINED,
                        tooltip="مجلد المكتبة",
                        icon_color="#FFFFFF",
                        on_click=lambda _event: self.open_library_dialog(),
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

    def _build_sidebar(self, summary: dict[str, int] | None = None) -> ft.Control:
        """شريط التصنيفات: الكل + كل مجلدات Data مع عدد الصور.

        بناء 280 بطاقة في كل رسم كان يكلّف مئة مللي ثانية، وأثناء تجهيز
        المصغرات يتغيّر العدد مع كل دفعة فيُعاد البناء دائماً. البطاقات لا
        تتغيّر إلا إذا تغيّرت التصنيفات أو التصنيف المختار، فالعدد وحده يُكتب
        في مكانه.
        """
        if summary is None:
            summary = self.library.summary_counts()
        counts = self.library.category_counts()
        categories = self.library.categories()
        duplicates = len(self.library.duplicate_groups_live())
        trashed = self.library.count("trashed")
        signature = (tuple(categories), self.active_category)
        cache = getattr(self, "_sidebar_cache", None)
        if cache is not None and cache[0] == signature:
            cached = cache[2]
            cached["all"].value = str(summary["ok"])
            for category in categories:
                cached[category].value = str(counts.get(category, 0))
            cached["trash"].value = str(trashed)
            cached["dupes"].value = str(duplicates)
            return cache[1]
        texts: dict[str, ft.Text] = {}
        all_tile = self._category_tile(
            None,
            "الكل",
            summary["ok"],
            ft.Icons.PHOTO_LIBRARY_OUTLINED,
        )
        texts["all"] = self._count_text_of(all_tile)
        tiles: list[ft.Control] = [all_tile]
        for category in categories:
            tile = self._category_tile(
                category,
                category or "بدون تصنيف",
                counts.get(category, 0),
                ft.Icons.FOLDER_OUTLINED,
            )
            texts[category] = self._count_text_of(tile)
            tiles.append(tile)

        sidebar = ft.Container(
            width=270,
            bgcolor=CARD,
            border_radius=16,
            border=ft.Border.all(1, BORDER),
            padding=ft.Padding.all(10),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.CATEGORY_OUTLINED, size=18, color=PRIMARY),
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
                    ft.Divider(height=1, color=BORDER),
                    ft.Container(
                        border_radius=10,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=9),
                        on_click=lambda _event: self._dedupe_scan(),
                        content=ft.Row(
                            [
                                ft.Icon(
                                    ft.Icons.CONTENT_COPY_OUTLINED,
                                    size=17,
                                    color="#94A3B8",
                                ),
                                ft.Text("التكرارات", size=13, color=TEXT, expand=True),
                                texts.setdefault(
                                    "dupes", ft.Text(str(duplicates), size=11, color=MUTED)
                                ),
                            ],
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                    ft.Container(
                        border_radius=10,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=9),
                        on_click=lambda _event: self._trash_dialog(),
                        content=ft.Row(
                            [
                                ft.Icon(ft.Icons.DELETE_OUTLINE, size=17, color="#94A3B8"),
                                ft.Text("السلة", size=13, color=TEXT, expand=True),
                                texts.setdefault(
                                    "trash", ft.Text(str(trashed), size=11, color=MUTED)
                                ),
                            ],
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                ],
                expand=True,
                spacing=4,
            ),
        )
        self._sidebar_cache = (signature, sidebar, texts)
        return sidebar

    def _category_tile(
        self,
        category: str | None,
        label: str,
        count: int,
        icon: ft.IconData,
    ) -> ft.Container:
        selected = self.active_category == category
        count_text = ft.Text(str(count), size=11, color=MUTED)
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
                    count_text,
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _count_text_of(self, tile: ft.Container) -> ft.Text:
        """نص العدد في آخر صف بطاقة التصنيف، ليُحدَّث بلا إعادة بناء البطاقة."""
        row = tile.content
        assert isinstance(row, ft.Row), "بطاقة التصنيف بلا صف"
        last = row.controls[-1]
        assert isinstance(last, ft.Text), "آخر عنصر في بطاقة التصنيف ليس نصاً"
        return last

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
        # البحث لا يُعاد بناؤه مع كل حرف: ننتظر توقف الكتابة لحظة قصيرة.
        if self._search_timer is not None:
            self._search_timer.cancel()
        self._search_timer = threading.Timer(SEARCH_DELAY_MS / 1000, self._apply_search)
        self._search_timer.daemon = True
        self._search_timer.start()

    def _apply_search(self) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - خيط خلفي
            self._refresh_list(update=True)

    def _on_toggle_duplicates(self, event) -> None:
        self.hide_duplicates = bool(event.control.value)
        self._refresh_list(update=True)

    def _refresh_list(self, update: bool = True) -> None:
        """يعيد ضبط النتائج ويبني الصفحة الأولى فقط."""
        self._exclude = self.library.dedupe_excluded() if self.hide_duplicates else []
        self._loaded = 0
        self._card_slots.clear()
        self._badges.clear()
        self.selected.clear()
        self.grid.controls = []
        page, total = self.library.page_with_total(
            0, PAGE_SIZE, self.active_category, self.query, self._exclude
        )
        self._total = total
        if page:
            self.grid.controls.extend(self._card(entry) for entry in page)
            self._loaded = len(page)
        self._sync_list_area()
        scope = self._scope_label()
        suffix = " · بدون المكرر" if self.hide_duplicates else ""
        if self.query.strip():
            self.count_text.value = f"{self._total} نتيجة في «{scope}»{suffix}"
        else:
            self.count_text.value = f"{self._total} صورة في «{scope}»{suffix}"
        if update:
            self.list_area.update()
            self.count_text.update()

    def _append_page(self, update: bool = True) -> None:
        """يضيف الصفحة التالية إلى الشبكة."""
        if self._loaded >= self._total:
            return
        # نفس مسار الصفحة الأولى: نتيجة البحث محفوظة في المكتبة، فالصفحة
        # التالية لا تعيد مسح الجدول.
        page, _total = self.library.page_with_total(
            self._loaded,
            PAGE_SIZE,
            self.active_category,
            self.query,
            self._exclude,
        )
        if not page:
            self._loaded = self._total
            return
        self.grid.controls.extend(self._card(entry) for entry in page)
        self._loaded += len(page)
        self._sync_list_area()
        if update:
            self.list_area.update()

    def _sync_list_area(self) -> None:
        if self._loaded == 0:
            self.list_area.controls = [self._empty_state()]
        elif self.select_mode:
            self.list_area.controls = [self._selection_bar(), self.grid, self._footer()]
        else:
            self.list_area.controls = [self.grid, self._footer()]

    # -- التحديد المتعدد ---------------------------------------------------

    def _on_toggle_select_mode(self, _event) -> None:
        """يدخل ويخرج من وضع التحديد؛ الخروج يلغي التحديد."""
        self.select_mode = not self.select_mode
        if not self.select_mode:
            self.selected.clear()
        self._refresh_list()

    def _on_card_click(self, entry: Entry) -> None:
        if self.select_mode:
            self._toggle_selection(entry)
        else:
            self.show_detail(entry)

    def _toggle_selection(self, entry: Entry) -> None:
        if entry.rel_path in self.selected:
            self.selected.pop(entry.rel_path, None)
        else:
            self.selected[entry.rel_path] = entry
        badge = self._badges.get(entry.rel_path)
        if badge is not None:
            self._paint_badge(badge, entry.rel_path in self.selected)
        self._sync_list_area()
        self.page.update()

    @staticmethod
    def _paint_badge(badge: ft.Container, chosen: bool) -> None:
        """يعلّم البطاقة كمختارة: علامة صح، أو علامة إضافة لما لم يُحدَّد بعد."""
        badge.bgcolor = ACCENT if chosen else "#FFFFFFCC"
        badge.border = ft.Border.all(1, ACCENT if chosen else BORDER)
        icon = badge.content
        if isinstance(icon, ft.Icon):
            icon.icon = ft.Icons.CHECK if chosen else ft.Icons.ADD
            icon.color = "#1F2937" if chosen else "#94A3B8"

    def _selection_bar(self) -> ft.Control:
        count = len(self.selected)
        return ft.Container(
            bgcolor="#0F172A",
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=14, vertical=6),
            content=ft.Row(
                [
                    ft.Text(f"تم تحديد {count}", size=12, color="#FFFFFF"),
                    # بلا عنصر متمدد: صف يلتف يحتوي عنصراً متمدداً يمتد إلى
                    # ارتفاع الفراغ المتبقي ويغطي الشبكة بكتلة رمادية.
                    ft.TextButton(
                        "تدوير",
                        icon=ft.Icons.ROTATE_RIGHT,
                        on_click=self._batch_rotate,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.TextButton(
                        "قص",
                        icon=ft.Icons.CROP,
                        on_click=self._batch_crop,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.TextButton(
                        "تصدير",
                        icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                        on_click=self._batch_export,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.TextButton(
                        "حذف",
                        icon=ft.Icons.DELETE_OUTLINE,
                        on_click=self._batch_delete,
                        style=ft.ButtonStyle(color="#FCA5A5"),
                    ),
                    ft.IconButton(
                        ft.Icons.CLOSE,
                        tooltip="إلغاء التحديد",
                        icon_color="#FFFFFF",
                        on_click=self._on_toggle_select_mode,
                    ),
                ],
                wrap=True,
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _batch_entries(self) -> list[Entry]:
        return list(self.selected.values())

    def _exit_select_mode(self) -> None:
        self.select_mode = False
        self.selected.clear()

    def _batch_rotate(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        for entry in entries:
            self.library.rotate_entry(entry, 1)
        self._exit_select_mode()
        self._refresh_list()
        self._toast(f"تم تدوير {len(entries)} صورة")

    def _batch_crop(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        # القص يحتاج يداً على كل صورة: نمر عليها واحدة بعد الأخرى
        self.crop_queue = entries[1:]
        first = entries[0]
        self._exit_select_mode()
        self.show_crop(first, return_to_detail=False)

    def _batch_export(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        written = 0
        failed: list[str] = []
        for entry in entries:
            try:
                self.library.export_entry(entry)
                written += 1
            except Exception as exc:
                failed.append(f"{entry.name}: {exc}")
        self._exit_select_mode()
        self._refresh_list()
        if failed:
            self._error(f"صُدّرت {written} صورة، وتعذر {len(failed)}: {failed[0]}")
        else:
            self._toast(f"صُدّرت {written} صورة إلى مجلد Edited")

    def _batch_delete(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return

        def confirm(_event) -> None:
            self.page.pop_dialog()
            for entry in entries:
                self.library.trash(entry)
            self._exit_select_mode()
            self._refresh_list()
            self._toast_undo(
                f"نُقلت {len(entries)} صورة إلى السلة",
                lambda: self._undo_batch_trash(entries),
            )

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("حذف الصور"),
            content=ft.Text(
                f"هل تريد حذف {len(entries)} صورة؟ ستُنقل إلى سلة البرنامج "
                "ويمكن استرجاعها من الشريط الجانبي."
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

    def _undo_batch_trash(self, entries: list[Entry]) -> None:
        for entry in entries:
            with contextlib.suppress(Exception):
                self.library.restore_from_trash(entry)
        self._refresh_list()

    def _footer(self) -> ft.Control:
        remaining = max(0, self._total - self._loaded)
        text = f"عرض {self._loaded} من {self._total}"
        controls: list[ft.Control] = [
            ft.Text(text, size=11, color=MUTED),
            ft.Container(expand=True),
        ]
        if remaining:
            controls.append(
                ft.TextButton(
                    f"عرض {min(PAGE_SIZE, remaining)} أخرى",
                    icon=ft.Icons.EXPAND_MORE,
                    on_click=lambda _event: self._load_more(),
                )
            )
        return ft.Container(
            padding=ft.Padding.symmetric(vertical=6),
            content=ft.Row(controls, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        )

    def _load_more(self) -> None:
        self._append_page(update=True)

    def _on_grid_scroll(self, event) -> None:
        """يحمّل الصفحة التالية عند الاقتراب من آخر الشبكة."""
        if self._loaded >= self._total:
            return
        pixels = getattr(event, "pixels", 0) or 0
        max_extent = getattr(event, "max_scroll_extent", 0) or 0
        if max_extent and max_extent - pixels <= 600:
            self._append_page(update=True)

    def _empty_state(self) -> ft.Control:
        category_empty = self.active_category is not None and not self.library.count_matching(
            self.active_category, ""
        )
        if self.query.strip():
            title = "لا توجد نتائج مطابقة"
            subtitle = "جرّب كلمة بحث أخرى أو امسح خانة البحث."
            show_add = False
        elif category_empty:
            title = "لا توجد صور في هذا التصنيف"
            subtitle = "أضف صورة إلى هذا التصنيف أو اختر تصنيفاً آخر."
            show_add = True
        elif not self.library.count():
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
        # البطاقة تعرض مصغرة صغيرة مخصّصة لها، لا الأصل الكامل: شبكة من 120
        # بطاقة كانت تفكّ ترميز 120 صورة كاملة.
        card = entry.card_path
        if card is not None:
            source = str(card)
        elif entry.has_thumbnail:
            source = str(entry.thumb_path)
        else:
            source = str(entry.path)
        base_media = ft.Container(
            # المصغرة تتمدد، والشرح يحتفظ بارتفاعه: البطاقة تملأ خليتها مهما
            # كان مقاس النافذة، ولا يُقص نصها.
            expand=True,
            image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
        )
        media: ft.Control = base_media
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
                            ft.Text(f"×{len(group)}", size=10, color="#FFFFFF"),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                )
            )
        badge: ft.Control | None = None
        if not entry.has_thumbnail:
            badge = ft.Container(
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
            overlays.append(badge)
        if self.select_mode:
            badge_control = ft.Container(
                right=8,
                top=8,
                border_radius=14,
                padding=ft.Padding.all(5),
                content=ft.Icon(ft.Icons.CHECK, size=14, color="#1F2937"),
            )
            self._badges[entry.rel_path] = badge_control
            self._paint_badge(badge_control, entry.rel_path in self.selected)
            overlays.append(badge_control)
        if overlays:
            # Stack بلا expand يقيس نفسه بأطفاله، فيضيع تمدد المصغرة تحته.
            media = ft.Stack([media, *overlays], expand=True)

        # البطاقة تُسجّل نفسها حتى يبدّل العامل صورتها حين تصبح المصغرة جاهزة
        self._card_slots[entry.rel_path] = (entry, base_media, badge)
        if card is None:
            self.thumbs.request(entry)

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
            on_click=lambda _event, item=entry: self._on_card_click(item),
            content=ft.Column(
                [
                    media,
                    ft.Container(
                        height=CARD_CAPTION_HEIGHT,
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

    def _entry_for_thumb(self, rel_path: str) -> Entry | None:
        slot = self._card_slots.get(rel_path)
        if slot is not None:
            return slot[0]
        return self.library.entries.get(rel_path)

    def _on_thumb_ready(self, entry: Entry) -> None:
        """يستبدل صورة البطاقة حين تصبح مصغرتها جاهزة، من خيط العامل."""
        slot = self._card_slots.get(entry.rel_path)
        if slot is None:
            return
        _, media, badge = slot
        source = entry.card_path or entry.thumb_path
        if source is None:
            return
        try:
            media.image = ft.DecorationImage(src=str(source), fit=ft.BoxFit.COVER)
            media.update()
            if badge is not None:
                badge.visible = False
                badge.update()
        except Exception:  # pragma: no cover - نافذة أُغلقت
            pass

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
        existing = self.library.entry_for_path(source)
        if existing is not None:
            # الصورة مسجّلة بالفعل: لا نمرّرها على نموذج الإضافة حتى لا يطمس
            # الاسم الافتراضي اسماً مخصّصاً محفوظاً.
            self.show_detail(existing)
            self._toast("هذه الصورة موجودة بالفعل في المكتبة")
            return
        date = parse_timestamp(source.stem)
        if date is None:
            date = datetime.fromtimestamp(source.stat().st_mtime)
        self.show_add_form(source, date)
