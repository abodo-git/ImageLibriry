"""مجلد المكتبة: إنشاؤه أول مرة، وتغييره لاحقاً، وحفظ الاختيار خارج المكتبة.

المشكلة التي يحلّها هذا الملف: البرنامج كان يفترض أن مجلد Data موجود بجواره،
فإن غاب لا يجد المستخدم باباً يدخل منه: تحذير أحمر بلا زر. الآن يُعرض المسار
الفعلي، ويُعرض إنشاء المجلد أو اختيار مجلد آخر، ويُحفظ الاختيار في ملف
إعدادات خارج المكتبة (``core.settings_file``) حتى لا يضيع مع المجلد الذي
يصفه. ومن يفتح مجلد مكتبة قائماً يجد فهرسه كما هو، لا مكتبة فارغة.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import flet as ft

import failure_log
import selftest
from core import (
    COLOUR_GRID,
    COLOUR_GRIDS,
    COLOUR_THRESHOLD_MAX,
    COLOUR_THRESHOLD_MIN,
    HASH_SAMPLE,
    Library,
    count_images_in,
    duration_count,
    photo_count,
    preview_count,
    resolve_library_root,
    save_library_root,
    settings_file,
)
from thumbs import ThumbWorker
from ui.base import (
    ScreenBase,
    failure_text,
    integrity_headline,
    integrity_rows,
)
from ui.labels import photo_verb, size_label
from ui.library import reason_text
from ui.theme import ACCENT, BORDER, DANGER, MUTED, TEXT

# أقل مدة بين تحديثي عدد إعادة القراءة: العدد يتغيّر مع كل صورة
RESCAN_STATUS_MS = 150

# تكلفة إعادة حساب بصمة واحدة من مصغرتها، مقيسة على 2,000 صورة حقيقية
# (0.43 مللي للصورة). الرقم يُقال قبل التغيير، لا بعد أن ينتظر المستخدم.
COLOUR_SECONDS_PER_PHOTO = 0.00043
# الاسترجاع عند نسبة الخطأ نفسها 0.100%، على 39 صورة بثلاث نسخ مشتقة.
COLOUR_RETRIEVAL = {4: "99.1%", 8: "90.6%", 12: "82.9%"}


class SettingsScreen(ScreenBase):
    """حوار مجلد المكتبة: عرض المسار، إنشاء، اختيار، وحفظ الاختيار."""

    def open_library_dialog(self, *, first_run: bool = False) -> None:
        """يعرض حوار مجلد المكتبة، ويقول سبب تعذّره بدل نافذة لا تظهر.

        وهو الحوار الذي يبقى الطريق مفتوحاً حين لا تُفتح المكتبة: فشله صامتاً
        يعني نافذة بلا مجلد وبلا طريق إلى اختياره.
        """
        try:
            self._open_library_dialog(first_run=first_run)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار مجلد المكتبة", exc))

    def _open_library_dialog(self, *, first_run: bool = False) -> None:
        """يعرض المسار الحالي والطريقين المتاحين: إنشاء المجلد أو اختياره."""
        data_dir = self.library.data_dir
        missing = not data_dir.is_dir()
        lines: list[ft.Control] = [
            ft.Text(f"مجلد البيانات: {data_dir}", size=13, color=TEXT, selectable=True),
        ]
        if self._startup_error:
            # سبب الفشل يُعرض هنا أيضاً: زر "إعادة المحاولة" بلا سبب مكتوب
            # بجانبه يترك المستخدم يضغط بلا أن يعرف ما الذي فشل.
            lines.insert(0, ft.Text(self._startup_error, size=12, color="#991B1B"))
        found_here = count_images_in(self.library.root) if missing else 0
        if missing:
            lines.append(
                ft.Text(
                    "المجلد غير موجود. أنشئه في هذا المسار، أو اختر مجلداً آخر "
                    "تسكن فيه مكتبتك.",
                    size=12,
                    color=MUTED,
                )
            )
            if found_here:
                # مجلد فيه صور بالفعل: "أنشئ المجلد" وحدها تعطي مكتبة فارغة
                # ويظن المستخدم أن صوره لم تُرَ. الرقم يفرّق بين الحالتين.
                lines.append(
                    ft.Text(
                        f"وفي هذا المجلد {photo_count(found_here)} خارج Data. "
                        "استيرادها ينشئ Data ويضعها فيه، بدل مكتبة فارغة.",
                        size=12,
                        color=MUTED,
                    )
                )
        else:
            lines.append(
                ft.Text(
                    "اختر مجلداً آخر لنقل المكتبة إلى قرص أو مجلد مختلف.",
                    size=12,
                    color=MUTED,
                )
            )
        previews, preview_bytes = self.library.preview_stats()
        if previews:
            # التنظيف هنا لأنه سؤال عن حجم مجلد المكتبة، والمكان الذي يقرأ
            # فيه المستخدم الحجم هو المكان الذي يجب أن يجد فيه الحل.
            summary = (
                f"معاينات مؤقتة: {preview_count(previews)}، "
                f"{size_label(preview_bytes)}"
            )
            lines.append(
                ft.Row(
                    [
                        ft.Text(summary, size=11, color=MUTED),
                        ft.TextButton(
                            "تنظيف",
                            icon=ft.Icons.CLEANING_SERVICES,
                            on_click=self._clear_previews,
                        ),
                    ],
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )
            )
        # صيانة نادرة وأبطأ من التحديث العادي، فمكانها هنا لا في الشريط
        # العلوي: سهمان دائريان متجاوران يجعلان الشخص يختار الأبطأ سهواً.
        lines.append(
            ft.Row(
                [
                    ft.Text(
                        "إعادة القراءة تقرأ كل صورة من جديد وتتجاهل حجمها "
                        "وتاريخها، فتُلتقط صورة تغيّر محتواها ولم يتغيّر حجمها "
                        "ولا تاريخها. أبطأ من التحديث العادي.",
                        size=11,
                        color=MUTED,
                        expand=True,
                    ),
                    ft.TextButton(
                        "إعادة القراءة",
                        icon=ft.Icons.RESTART_ALT,
                        tooltip="إعادة القراءة من القرص",
                        on_click=self._rescan_from_disk,
                    ),
                ],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        note = getattr(self, "_picker_note", None)
        if note:
            lines.insert(0, ft.Text(note, size=12, color="#991B1B"))
            self._picker_note = None
        path_field = ft.TextField(
            label="أو اكتب مسار مجلد المكتبة",
            hint_text=str(self.library.root),
            dense=True,
            expand=True,
        )
        lines.append(
            ft.Row(
                [
                    path_field,
                    ft.TextButton(
                        "استخدم هذا المسار",
                        icon=ft.Icons.CHECK,
                        on_click=lambda _event: self._use_library_path(path_field),
                    ),
                ],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        lines.extend(self._colour_section())
        lines.extend(self._integrity_section())
        lines.extend(self._selftest_section())
        lines.append(
            ft.Text(f"يُحفظ اختيارك في: {settings_file()}", size=11, color=MUTED)
        )

        actions: list[ft.Control] = []
        failed = self._failed_root
        if self._startup_error and failed is not None:
            # مكتبة فشل فتحها (فهرس مقفل، أو قرص لم يكن جاهزاً): المحاولة
            # تُعرض هنا حتى لا يضطر المستخدم إلى إغلاق البرنامج وفتحه.
            actions.append(
                ft.FilledButton(
                    "إعادة المحاولة",
                    icon=ft.Icons.REFRESH,
                    on_click=lambda _event: self._retry_library(failed),
                )
            )
        if missing and found_here:
            actions.append(
                ft.FilledButton(
                    "استيراد صور هذا المجلد",
                    icon=ft.Icons.DRIVE_FOLDER_UPLOAD_OUTLINED,
                    on_click=self._import_root_photos,
                    style=self._button_style(ACCENT, text_color="#1F2937"),
                )
            )
        if missing:
            actions.append(
                ft.FilledButton(
                    "إنشاء المجلد",
                    icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                    on_click=self._create_library_folder,
                    style=self._button_style(ACCENT, text_color="#1F2937"),
                )
            )
        actions.append(
            ft.OutlinedButton(
                "اختيار مجلد آخر",
                icon=ft.Icons.FOLDER_OPEN_OUTLINED,
                on_click=self._pick_library_folder,
            )
        )
        actions.append(
            ft.TextButton(
                "لاحقاً" if first_run else "إغلاق",
                on_click=lambda _event: self.close_dialog(),
            )
        )

        self.open_dialog(
            ft.AlertDialog(
                modal=first_run,
                title=ft.Text("مجلد المكتبة"),
                # المحتوى أطول من نافذة 640: صفّ «افحص المكتبة» كان يُرسم مقطوعاً
                # تحت صفّ الأزرار، وقسما «اختبار الأداء» وسطر مكان الحفظ لم
                # يُرسمَا. التمرير يُبقي صفّ الأزرار ثابتاً ويوصل إلى آخر سطر.
                scrollable=True,
                content=ft.Column(lines, tight=True, spacing=10),
                actions=actions,
            )
        )

    # ---- سلامة المكتبة ---------------------------------------------------
    def _integrity_section(self) -> list[ft.Control]:
        """سؤال واحد: هل يقول الفهرس ما يقوله القرص؟

        المكان هنا لأنها صيانة لا عمل. والفحص لا يصلح شيئاً عن قصد: صفٌّ بلا
        ملف وملفٌ بلا صفّ كلاهما يحتاج قرار من يملك الصور - أي النسختين
        الصحيحة، وهل يُعاد الصفّ أم يُحذف - وإصلاح يخمّن يمحو اسماً وقصّاً.
        """
        status = ft.Text("لم يُفحص بعد.", size=11, color=MUTED)
        start = ft.FilledButton(
            "افحص المكتبة", icon=ft.Icons.FACT_CHECK_OUTLINED, on_click=self._start_integrity
        )
        # إعادة البناء لا تظهر إلا حين يقول الفحص إن هناك ما لم يُقس أو ما
        # بُنيت مصغرته بإعدادات قديمة أو صفّاً انقطعت إعادة بنائه: زر دائم
        # يوهم بعمل دائم.
        rebuild = ft.TextButton(
            "أعِد بناء المصغرات التي لم تُقس أو تحتاج إعادة بناء",
            icon=ft.Icons.REFRESH,
            visible=False,
            on_click=self._start_rebuild,
        )
        # سطر لكل ما وجده الفحص: ما وجده، وما يعنيه لصوره، والزرّ الذي يصلحه.
        rows_box = ft.Column([], tight=True, spacing=8)
        self._integrity_controls = (status, start, rebuild)
        self._integrity_rows_box = rows_box
        return [
            ft.Divider(height=1, color=BORDER),
            ft.Text("سلامة المكتبة", size=12, weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text(
                "يقارن الفهرس بما على القرص في الاتجاهين: صور في الفهرس لا ملف "
                "لها، وملفات في المجلد لا صفّ لها. لا يصلح شيئاً ولا يمسّ صورة.",
                size=11,
                color=MUTED,
            ),
            ft.Row([start, rebuild], spacing=6),
            status,
            rows_box,
        ]

    def _render_integrity_rows(self, report) -> None:
        """يُرسم سطر لكل ما وجده الفحص، وزرّه إن كان له إصلاح في البرنامج."""
        box = getattr(self, "_integrity_rows_box", None)
        if box is None:  # pragma: no cover - قسم لم يُبنَ بعد
            return
        box.controls.clear()
        for row in integrity_rows(report):
            line: list[ft.Control] = [
                ft.Column(
                    [
                        ft.Text(row.found, size=12, color=TEXT),
                        ft.Text(row.meaning, size=11, color=MUTED),
                    ],
                    tight=True,
                    spacing=2,
                    expand=True,
                )
            ]
            handler = getattr(self, row.action, None) if row.action else None
            if row.fix is not None and handler is not None:
                line.append(ft.TextButton(row.fix, on_click=handler))
            elif row.fix is not None:
                # سطر يقول ما يُفعل، ولا زرّ: الزرّ يسقط حين لا يكون اسم الفعل
                # دالةً في هذه الشاشة (``getattr`` يُعيد None)، وكان السطر
                # يبقى بلا مخرج ولا كلمة. قيس (20:48): الأسماء الأربعة كلها
                # موجودة اليوم — فالحارس هو ما يمنع أن يسقط واحد بصمت.
                line.append(ft.Text(f"الإصلاح: {row.fix}", size=11, color=MUTED))
            box.controls.append(
                ft.Row(line, vertical_alignment=ft.CrossAxisAlignment.CENTER)
            )

    def _start_integrity(self, _event: ft.ControlEvent | None = None) -> None:
        running = getattr(self, "_integrity_thread", None)
        if running is not None and running.is_alive():
            return
        status, start, rebuild = self._integrity_controls
        rebuild.visible = False
        status.value = "جارٍ الفحص…"
        start.disabled = True
        self.page.update()

        def work() -> None:
            try:
                report = self.library.integrity_report()
            except Exception as exc:  # noqa: BLE001 - يُقال السبب لا يُبتلع
                message = failure_text("فحص المكتبة", exc)
                self.on_ui_thread(lambda: self._integrity_done(None, message))
                return
            self.on_ui_thread(lambda: self._integrity_done(report, ""))

        self._integrity_thread = threading.Thread(target=work, daemon=True)
        self._integrity_thread.start()

    def _integrity_done(self, report, error: str) -> None:
        status, start, rebuild = self._integrity_controls
        start.disabled = False
        if report is None:
            status.value = error or "تعذّر الفحص."
            self.page.update()
            return
        # سطر واحد فوق الأسطر: عدد ما يحتاج نظره. والتفاصيل في الأسطر وحدها،
        # فلا جملة تكرّر ما تحتها.
        status.value = integrity_headline(report)
        self._render_integrity_rows(report)
        rebuild.visible = bool(
            report.unmeasured
            or report.stale_settings
            or report.orphan_backups
            or report.no_thumbnail
        )
        self.page.update()

    def _start_rebuild(self, _event: ft.ControlEvent | None = None) -> None:
        """يقيس ما لم يُقس: يمشي على الصفوف التي بصمتها غائبة أو قديمة.

        المسار الوحيد: بانِي المصغرة نفسه، فلا يصير للإجراء كاتب ثانٍ.
        """
        running = getattr(self, "_rebuild_thread", None)
        if running is not None and running.is_alive():
            return
        status, _start, rebuild = self._integrity_controls
        status.value = "جارٍ إعادة بناء المصغرات…"
        rebuild.disabled = True
        # حوار تقدّم بعدّ وإيقاف، كما في كل دفعة أخرى في البرنامج. قيس (09:06):
        # إعادة البناء كانت سطراً واحداً ثابتاً «جارٍ إعادة بناء المصغرات…»
        # بلا عدد وبلا إيقاف، وصورة 6 ميغابكسل تأخذ 75 مللي ثانية — أي نحو
        # 25 دقيقة لمكتبة 20000 صورة، وهي الحالة التي يلقاها كل من يحدّث نسخته
        # (البصمة الجديدة تجعل كل صوره القديمة «لم تُقس»). من ينتظر 25 دقيقة
        # بلا عدّ يظنّ البرنامج تجمّد، ومن أراد أن يوقف لا يجد زرّاً.
        bar, count, name, stop = self.progress_dialog("إعادة بناء المصغرات", 0)
        name.value = "تُبنى مصغرة كل صورة من صورتها الأصلية"
        report_progress = self.progress_reporter(bar, count, name, stop)
        self.page.update()

        def work() -> None:
            try:
                report = self.library.integrity_report()
                targets = list(
                    dict.fromkeys(
                        list(report.unmeasured)
                        + list(report.stale_settings)
                        + list(report.orphan_backups)
                        # ومصغرة غابت عن القرص: التقرير يسمّيها «بلا مصغرة»
                        # ويترك زرّه بلا شيء يُصلحها. من ضغط «إعادة بناء
                        # المصغرات» يريد هذه بالذات.
                        + list(report.no_thumbnail)
                    )
                )
                total = len(targets)
                report_progress(0, total, name.value)
                built = 0
                failed: list[str] = []
                stopped = False
                for index, rel_path in enumerate(targets, start=1):
                    if stop.is_set():
                        # الإيقاف يقف بعد الصورة الحالية: ما بُني يبقى،
                        # والباقي يظلّ «لم يُقس» ويُعاد الزرّ ليكمله.
                        stopped = True
                        break
                    entry = self.library.entries.get(rel_path)
                    if entry is None:
                        continue
                    # صفّ واحد يفشل لا يوقف الباقي: زر واحد يعيد بناء مئة
                    # صورة، وفشل واحدة (قرص ممتلئ، ملف مقفول) لا يجوز أن
                    # يترك التسعة والتسعين. والعدد يُقال، والفحص بعده يعدّ
                    # ما بقي.
                    #
                    # و«لا يوقف الباقي» ليست «لا يُقال»: كان الفشل يُبتلع
                    # بصمت، فتقرأ الشاشة «أُعيد بناء 1» بلا اسم ولا سبب،
                    # وصاحبه لا يعرف أيّ صورة بقيت ولا لماذا. الباني نفسه
                    # يسجّل السبب في سجلّ فشل المصغرات، فيُقرأ من هناك ولا
                    # يُكتب كاتب ثانٍ.
                    try:
                        made = self.library.rebuild_thumbnail(entry)
                    except Exception:  # noqa: BLE001 - يُعدّ فشلاً ويُقرأ سببه
                        made = False
                    if made:
                        built += 1
                    else:
                        failed.append(rel_path)
                    report_progress(index, total, Path(rel_path).name)
                reasons = self.library.thumb_failure_map() if failed else {}
                after = self.library.integrity_report()
            except Exception as exc:  # noqa: BLE001 - يُقال السبب لا يُبتلع
                message = failure_text("إعادة بناء المصغرات", exc)
                self.on_ui_thread(lambda: self._rebuild_done(None, message, 0))
                return
            self.on_ui_thread(
                lambda: self._rebuild_done(
                    after, "", built, failed, reasons, stopped, total
                )
            )

        self._rebuild_thread = threading.Thread(target=work, daemon=True)
        self._rebuild_thread.start()

    def _rebuild_done(
        self,
        report,
        error: str,
        built: int,
        failed=(),
        reasons=None,
        stopped: bool = False,
        total: int = 0,
    ) -> None:
        status, _start, rebuild = self._integrity_controls
        rebuild.disabled = False
        # الحوار يُغلق قبل الكلمة: ما يُقال في حوار يُغلق في اللحظة نفسها لا
        # يقرأه أحد (القاعدة نفسها في القرار 4).
        self.close_progress_dialog()
        if report is None:
            status.value = error or "تعذّرت إعادة البناء."
            self.page.update()
            return
        if stopped:
            # الإيقاف يُقال بعدديه: من أوقف يعرف كم بُني وكم بقي، ويعرف أن
            # الزرّ يعود ليكمل — لا أن عمله ضاع.
            left = max(0, total - built)
            status.value = (
                f"أُوقف إعادة البناء بعد {photo_count(built, accusative=True)} من"
                f" {photo_count(total, accusative=True)}؛ والباقي"
                f" {photo_count(left)} لم تُقس بعد،"
                " والزرّ يكمله"
            )
            self._render_integrity_rows(report)
            rebuild.visible = bool(
                report.unmeasured
                or report.stale_settings
                or report.orphan_backups
                or report.no_thumbnail
            )
            self.page.update()
            return
        status.value = f"أُعيد بناء {photo_count(built)}. {integrity_headline(report)}"
        if failed:
            # الاسم والسبب: «تعذّر 1» تترك صاحب المكتبة يفتحها واحدة واحدة.
            name = Path(failed[0]).name
            record = (reasons or {}).get(failed[0])
            reason = reason_text(record) if record else None
            if reason is None:
                reason = "السبب غير معروف، وتفاصيله في تلميح البطاقة"
            status.value = (
                f"أُعيد بناء {photo_count(built)}،"
                f" و{photo_verb('تعذّر')} {photo_count(len(failed))}:"
                f" «{name}» — {reason}. {integrity_headline(report)}"
            )
        self._render_integrity_rows(report)
        rebuild.visible = bool(
            report.unmeasured
            or report.stale_settings
            or report.orphan_backups
            or report.no_thumbnail
        )
        self.page.update()

    # ---- اختبار الأداء ---------------------------------------------------
    def _selftest_section(self) -> list[ft.Control]:
        """زر واحد يكتب سجلاً يُرسَل: قراءة فقط، ومكانه هنا لأنه صيانة لا عمل."""
        status = ft.Text("لم يبدأ بعد.", size=11, color=MUTED)
        path_field = ft.TextField(
            value="", read_only=True, dense=True, text_size=11, visible=False
        )
        start = ft.FilledButton(
            "ابدأ اختبار الأداء", icon=ft.Icons.SPEED, on_click=self._start_selftest
        )
        stop = ft.TextButton(
            "إيقاف",
            icon=ft.Icons.STOP_CIRCLE_OUTLINED,
            visible=False,
            on_click=self._stop_selftest,
        )
        copy = ft.TextButton(
            "نسخ المسار",
            icon=ft.Icons.CONTENT_COPY,
            visible=False,
            on_click=self._copy_log_path,
        )
        open_dir = ft.TextButton(
            "فتح مجلد السجل",
            icon=ft.Icons.FOLDER_OPEN_OUTLINED,
            visible=False,
            on_click=self._open_log_folder,
        )
        self._selftest_controls = (status, path_field, start, stop, copy, open_dir)
        return [
            ft.Divider(height=1, color=BORDER),
            ft.Text("اختبار الأداء", size=12, weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text(
                "جولة قراءة فقط على مكتبتك: تفتح الفهرس، وتمشي على المجلد، وتقرأ "
                "مصغّرات، وتبحث، وتجمع المكرر، وتقارن لوناً. لا تلمس صورك ولا "
                "تكتب فيها، وتكتب سجلاً واحداً ترسله.",
                size=11,
                color=MUTED,
            ),
            ft.Row([start, stop, copy, open_dir], spacing=6),
            status,
            path_field,
        ]

    def _start_selftest(self, _event: ft.ControlEvent | None = None) -> None:
        running = getattr(self, "_selftest_thread", None)
        if running is not None and running.is_alive():
            return
        status, path_field, start, stop, _copy, _open_dir = self._selftest_controls
        self._selftest_stop = threading.Event()
        status.value = "جارٍ الاختبار…"
        start.disabled = True
        stop.visible = True
        path_field.visible = False
        self.page.update()

        def work() -> None:
            test = selftest.SelfTest(self.library, should_stop=self._selftest_stop.is_set)
            path = test.run()
            self.on_ui_thread(lambda: self._selftest_done(test, path))

        self._selftest_thread = threading.Thread(target=work, daemon=True)
        self._selftest_thread.start()

    def _stop_selftest(self, _event: ft.ControlEvent | None = None) -> None:
        event = getattr(self, "_selftest_stop", None)
        if event is not None:
            event.set()

    def _selftest_done(self, test: selftest.SelfTest, path: Path) -> None:
        status, path_field, start, stop, copy, open_dir = self._selftest_controls
        if test.log_error:
            status.value = "تعذّرت كتابة السجل. جرّب مرة أخرى."
        elif test.stopped:
            status.value = "توقّف قبل النهاية، وما قِيس محفوظ في السجل."
        else:
            status.value = "انتهى، والسجل جاهز."
        path_field.value = str(path)
        path_field.visible = not test.log_error
        start.disabled = False
        stop.visible = False
        copy.visible = not test.log_error
        open_dir.visible = not test.log_error
        self.page.update()

    def _copy_log_path(self, _event: ft.ControlEvent | None = None) -> None:
        status, path_field, *_rest = self._selftest_controls
        value = path_field.value or ""
        clipboard = getattr(self, "_clipboard", None)
        if clipboard is None:
            clipboard = ft.Clipboard()
            self._clipboard = clipboard
            # تسجيل خدمة الحافظة قد يفشل (نسخة بلا خدمات)، والنسخ نفسه
            # يُجرَّب بعده ويقول نتيجته في الحالة.
            with contextlib.suppress(Exception):
                self.page.services.append(clipboard)

        async def copy() -> None:
            try:
                await clipboard.set(value)
                status.value = "نُسخ المسار."
            except Exception:
                status.value = "حدّد المسار في المربع وانسخه بيدك."
            self.page.update()

        # تشغيل مهمة النسخ: لو تعذّر فالمسار معروض في المربع ليُنسخ بيده،
        # وهذا البديل مكتوب في الحالة.
        with contextlib.suppress(Exception):
            self.page.run_task(copy)

    def _open_log_folder(self, _event: ft.ControlEvent | None = None) -> None:
        _status, path_field, *_rest = self._selftest_controls
        folder = str(Path(path_field.value or "").parent)
        # فتح المجلد في مستكشف النظام: قد يفشل (مسار لم يعد)، والمسار نفسه
        # معروض وقابل للنسخ، فلا شيء يُفعل بالفشل.
        with contextlib.suppress(Exception):
            if sys.platform == "win32":
                os.startfile(folder)  # noqa: S606 - فتح مجلد المستخدم
            else:
                subprocess.Popen(["xdg-open", folder])  # noqa: S603,S607

    def _colour_section(self) -> list[ft.Control]:
        """مقاس الشبكة والحد الافتراضي: رقمان يخصّان مكتبته لا الشيفرة."""
        grid = self.library.colour_grid()
        threshold = self.library.colour_threshold()
        lines: list[ft.Control] = [
            ft.Divider(height=1, color="#E2E8F0"),
            ft.Text("مطابقة الألوان", size=13, weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text(
                "المقاس يحدد دقة بصمة اللون: خلية أصغر تقيس تفصيلاً أدق. "
                "تغييره يمسح البصمات ويُعاد حسابها مرة واحدة.",
                size=11,
                color=MUTED,
            ),
            ft.RadioGroup(
                value=str(grid),
                on_change=self._on_colour_grid,
                content=ft.Column(
                    [
                        ft.Radio(value=str(size), label=self._grid_label(size))
                        for size in COLOUR_GRIDS
                    ],
                    tight=True,
                    spacing=2,
                ),
            ),
            ft.Text(f"الحد الافتراضي: {threshold:g}", size=12, color=TEXT),
            ft.Slider(
                min=COLOUR_THRESHOLD_MIN,
                max=COLOUR_THRESHOLD_MAX,
                divisions=int(COLOUR_THRESHOLD_MAX - COLOUR_THRESHOLD_MIN),
                value=threshold,
                label="{value}",
                on_change_end=self._on_colour_threshold,
            ),
            ft.Text(
                "الرقم مسافة لونية على المقياس نفسه المكتوب تحت كل صورة "
                "مقترحة: أصغرها أقرب، والصفر لون مطابق. الصور التي مسافتها "
                "أقل من الحد تُعرض قريبة لوناً، وتغييره لا يمسّ البصمات.",
                size=11,
                color=MUTED,
            ),
        ]
        lines.extend(self._colour_failure_lines())
        return lines

    def _colour_failure_lines(self) -> list[ft.Control]:
        """صور تعذّرت قراءة بصمتها: تُقال هنا لأنها لا تظهر في «قريبة لوناً».

        صورة بلا بصمة لا تدخل المقارنة، فمكان إخبار المستخدم هو القسم الذي
        يشرح المقارنة نفسها. والسبب يُقال لأنه ما يوجّه الخطوة التالية.
        """
        failed = self.library.count_colour_failures()
        if not failed:
            return []
        reasons = self.library.colour_failure_map()
        # السبب المخزَّن نصّ النظام كما كتبه العامل، فلا يُعرض على شاشة عربية
        # بلفظه: يُترجم بـ``reason_text`` كما يفعل شريط المصغرات، وما لا يُعرف
        # يُقال إنه غير معروف (قرار 77). وكان السطر يقول
        # «أول سبب: cannot identify image file».
        first = reason_text(next(iter(reasons.values()), "")) or "السبب غير معروف"
        return [
            ft.Text(
                f"{photo_count(failed)} تعذّرت قراءة بصمتها اللونية، فلا تظهر في "
                f"«قريبة لوناً». أول سبب: {first}",
                size=11,
                color=DANGER,
            )
        ]

    @staticmethod
    def _grid_label(size: int) -> str:
        """المقاس وتكلفته في الاسترجاع، والمقاس الافتراضي يقول إنه الموصى به."""
        label = f"{size}×{size} · استرجاع {COLOUR_RETRIEVAL[size]}"
        if size == COLOUR_GRID:
            return label + " · الموصى به"
        return label + " · متاح وغير موصى به"

    def _on_colour_grid(self, event) -> None:
        self._choose_colour_grid(int(event.control.value))

    def _choose_colour_grid(self, grid: int) -> None:
        """يقول ما سيحدث بالرقم المقيس قبل أن يمسح بصمة واحدة."""
        if grid == self.library.colour_grid():
            return
        count = self.library.signature_count()
        seconds = count * COLOUR_SECONDS_PER_PHOTO
        when = duration_count(seconds) if count else "لا شيء الآن"
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text(f"تغيير المقاس إلى {grid}×{grid}"),
                content=ft.Column(
                    [
                        ft.Text(
                            f"ستُمسح بصمة اللون لـ{photo_count(count)}، "
                            f"وتُعاد في الخلف مرة واحدة: {when}.",
                            size=12,
                            color=TEXT,
                        ),
                        ft.Text(
                            "التقدير من قياس على صور حقيقية: نصف مللي ثانية "
                            "للصورة، أي نحو خمس ثوانٍ لكل عشرة آلاف صورة.",
                            size=11,
                            color=MUTED,
                        ),
                        ft.Text(
                            "الصور نفسها لا تُمسّ، وأثناء إعادة الحساب لا تظهر "
                            "اقتراحات الألوان.",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    tight=True,
                    spacing=8,
                ),
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        on_click=lambda _event: self.close_dialog(),
                    ),
                    ft.FilledButton(
                        "امسح وأعد الحساب",
                        on_click=lambda _event: self._apply_colour_grid(grid),
                    ),
                ],
            )
        )

    def _apply_colour_grid(self, grid: int) -> None:
        """يمسح البصمات مرة واحدة، ثم يشغّل الحساب في الخلف.

        الكتابة محروسة: فشلها كان يخرج من المعالج والحوار مفتوح، فلا كلمة
        ولا مسح — قيس (12:45) في مسح الشجرة: ثلاثة معالجات تنادي المكتبة بلا
        حارس يغطّي الفهرس.
        """
        try:
            cleared = self.library.set_colour_grid(grid)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("مسح بصمات اللون", exc))
            return
        self.close_dialog()
        self.open_library_dialog()
        starter = getattr(self, "_start_colour_backfill", None)
        if starter is not None:
            starter()
        self._toast(f"أُبطلت بصمة اللون لـ{photo_count(cleared)}، ويُعاد حسابها الآن")

    def _on_colour_threshold(self, event) -> None:
        try:
            value = float(event.control.value)
            self.library.set_colour_threshold(value)
        except (OSError, ValueError, sqlite3.Error) as exc:
            # الحدّ يُحفظ في الفهرس: فشل حفظه يعني أنه يعود إلى سابقه عند
            # التشغيل التالي، فلا يُقال «صار» قبل أن يُكتب.
            self._error(failure_text("حفظ حدّ اللون", exc))
            return
        self._toast(f"الحد الافتراضي صار {value:g}")

    def _clear_previews(self, _event) -> None:
        """يحذف المعاينات المؤقتة: تُبنى عند الطلب، فحذفها لا يفقد صورة."""
        try:
            report = self.library.clear_previews()
        except (OSError, ValueError, sqlite3.Error) as exc:
            # الحذف يمسح ملفات ويكتب الفهرس: فشله يُقال، والحوار يبقى قائماً.
            self._error(failure_text("حذف المعاينات", exc))
            return
        self.close_dialog()
        self.open_library_dialog()
        said = f"حُذفت {preview_count(report.deleted)} وتحرّر {size_label(report.freed)}"
        if report.failed:
            # ملف معاينة مفتوح في نافذة عرض لا يُحذف، وهو ليس عطلاً: يُقال
            # الذي تعذّر مع الذي حُذف، فلا تبدو الكلمة كأنها نجحت كلها.
            said = (
                f"تعذّر حذف {preview_count(report.failed)} من المعاينات، أوّلها"
                f" «{report.failure_name}»: {report.failure}."
                f" {said}"
            )
        self._toast(said)

    def _rescan_from_disk(self, _event) -> None:
        """القراءة الكاملة: تتجاهل قياس الحجم والتاريخ، وهو قياس يكذب أحياناً."""
        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            self._rescan_now()
            return
        self.close_dialog()
        # مئة ألف صورة تعني قراءة جيجابايتات: العمل يمشي في خيط، والإيقاف
        # متاح بين صورة وأخرى، وما فُحص يُحفظ.
        stop = threading.Event()
        status = ft.Text("جارٍ إعادة قراءة كل الصور من القرص…", size=12, color=MUTED)
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text("إعادة القراءة من القرص"),
                content=ft.Column(
                    [
                        status,
                        ft.Text(
                            "تُقرأ الصور واحدة بعد الأخرى، ويُحفظ ما فُحص منها. "
                            "الإيقاف لا يفقد شيئاً، والباقي يُقرأ في المرة التالية.",
                            size=11,
                            color=MUTED,
                        ),
                        ft.Text(
                            "العدد يعني ما قُرئ من صور الفهرس، لا ما سيبقى بعد الانتهاء. "
                            "والعدد الكلي يُثبَّت من لحظة البدء، فلا يتحرك تحتك أثناء"
                            " القراءة؛ وإن تغيّرت المكتبة في أثنائها يُقال في النهاية.",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    tight=True,
                    spacing=8,
                ),
                actions=[
                    ft.TextButton(
                        "إيقاف",
                        on_click=lambda _event: self._stop_rescan(stop, status),
                    )
                ],
            )
        )
        runner(self._rescan_now, stop, status)

    def _stop_rescan(self, stop: threading.Event, status: ft.Text) -> None:
        stop.set()
        status.value = "جارٍ الإيقاف بعد الصورة الحالية …"
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.page.update()

    def _rescan_now(self, stop=None, status=None) -> None:
        progress_cb = None
        if status is not None:
            last = [0.0]

            def progress(done: int, total: int, _name: str) -> None:
                if stop is not None and stop.is_set():
                    return  # سطر «جارٍ الإيقاف …» يبقى، فلا يمحوه عدّ
                # تحديث العدد مقيَّد: مئة ألف تحديث تزحم الحلقة بلا فائدة
                now = time.monotonic()
                if done < total and now - last[0] < RESCAN_STATUS_MS / 1000:
                    return
                last[0] = now
                self.on_ui_thread(lambda: self._set_rescan_status(status, done, total))

            progress_cb = progress
        try:
            report = self.library.rescan_from_disk(
                should_stop=stop.is_set if stop is not None else None,
                progress=progress_cb,
            )
        except Exception as exc:  # pragma: no cover - خيط خلفي
            message = failure_text("إعادة القراءة من القرص", exc)
            self.on_ui_thread(lambda: self._finish_rescan(None, message))
            return
        self.on_ui_thread(lambda: self._finish_rescan(report, ""))

    def _set_rescan_status(self, status, done: int, total: int) -> None:
        """العدد يقول ما يعنيه: صور قُرئت من صور الفهرس، لا وعداً بما سيبقى."""
        status.value = (
            f"قُرئت {photo_count(done)}"
            f" من {photo_count(total, accusative=True)} في الفهرس"
        )
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.page.update()

    def _finish_rescan(self, report, error: str) -> None:
        """إغلاق حوار القراءة وقول نتيجتها على خيط الواجهة."""
        self.close_dialog()
        if report is None:
            self._error(error)
            return
        self.show_library()
        said = self._rescan_result(report)
        # مقام يتحرك تحت عين القارئ بلا كلمة كذب. والمقروء M ثُبِّت في البدء،
        # فإن اختلف عدّ المكتبة في النهاية يُقال مرة واحدة: كانت M وصارت M′.
        now = self.library.count("ok")
        if report.planned and now != report.planned:
            said += (
                f"، والمكتبة كانت {photo_count(report.planned)} في البدء"
                f" وصارت {photo_count(now)} في النهاية"
            )
        self._toast(said)

    @staticmethod
    def _rescan_result(report) -> str:
        """ما فعله الإجراء فعلاً: قرأ كم، وتغيّر كم — في جملة واحدة دائماً.

        كان لكل حال سطرها: حالٌ يقول «تغيّر محتوى N» بلا كم قُرئ، وحالٌ يقول
        «أضيفت N» بلا الاثنين. ومن قرأ «تغيّر 3» لا يعرف أغيّر ثلاثاً من عشرة
        أم من مئة ألف. والسطر يقول الاثنين، ثم ما وقع من إضافات وتغييرات.
        """
        if report.cancelled:
            return (
                f"أُوقفت إعادة القراءة بعد {photo_count(report.checked, accusative=True)}"
                f" من {photo_count(report.planned, accusative=True)}، وتغيّر محتوى"
                f" {photo_count(report.changed, accusative=True)}."
                " أعدها لإكمال الباقي"
            )
        head = (
            f"أُعيدت القراءة: قُرئت {photo_count(report.checked)}"
            f" من {photo_count(report.planned, accusative=True)}"
        )
        parts: list[str] = []
        if report.changed:
            # «تغيّر المحتوى» ادّعاء عن الملف كله، والمقارنة أول 128 كيلوبايت:
            # تُقال المسافة المفحوصة حتى لا يُفهم الرقم أكبر مما هو.
            parts.append(
                f"تغيّر محتوى {photo_count(report.changed, accusative=True)}"
                f" في أول {size_label(HASH_SAMPLE)} من كل صورة، وتُبنى مصغراتها"
                " من جديد"
            )
        if report.added:
            parts.append(f"أُضيفت {photo_count(report.added)}")
        if not parts:
            # مسافة المقارنة تُقال هنا أيضاً: «لم يتغيّر» بلا «قورن أول كم»
            # تترك القارئ يحسب أن الملف كله قُورن.
            return (
                f"{head}، ولم يتغيّر منها شيء"
                f" — قورن أول {size_label(HASH_SAMPLE)} من كل صورة"
            )
        return f"{head}، و" + "، و".join(parts)

    def _retry_library(self, root: Path) -> None:
        """يعيد فتح المكتبة التي فشل فتحها بعد أن يزول السبب."""
        self.close_dialog()
        self._reload_library(root)

    def _create_library_folder(self, _event) -> None:
        """ينشئ Data في المسار المتوقع ثم يعيد فحص المكتبة."""
        target = self.library.data_dir
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._error(failure_text("إنشاء المجلد", exc))
            return
        self.close_dialog()
        self._reload_library(self.library.root)
        self._toast(f"أُنشئ مجلد البيانات: {target}")

    def _import_root_photos(self, _event) -> None:
        """مجلد فيه صور ولا Data فيه: تُنشأ Data وتُستورد صوره بدل مكتبة فارغة.

        هذا الطريق هو ما كان ينقص: من اختار مجلد صوره من زر مجلد المكتبة كان
        يحصل على Data فارغ وصفر صور، ويظن أن البرنامج لم يرَ صوره.
        """
        self.close_dialog()
        try:
            self.library.data_dir.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError, sqlite3.Error) as exc:
            # ``data_dir`` يقرأ الفهرس قبل أن يُنشئ؛ و``OSError`` وحده كان
            # يترك قفل الفهرس يخرج من المعالج بلا كلمة (قيس 14:53).
            self._error(failure_text("إنشاء المجلد", exc))
            return
        self.library.data_available = True
        self._start_import(self.library.root, allow_own_folder=True)

    async def _pick_library_folder(self, _event) -> None:
        """يفتح منتقي المجلدات ويحوّل الاختيار إلى جذر مكتبة."""
        try:
            folder = await self.file_picker.get_directory_path(
                dialog_title="اختر مجلد المكتبة"
            )
        except Exception:  # pragma: no cover - يعتمد على البيئة
            # لا نافذة اختيار هنا: يعود الحوار نفسه ومعه حقل المسار، ورسالة
            # تقول ما جرى وما الطريق البديل.
            self._picker_note = (
                "لم تُفتح نافذة اختيار المجلدات: هذه البيئة لا توفّر نافذة "
                "اختيار. اكتب مسار المجلد في الحقل أعلاه واضغط «استخدم هذا المسار»."
            )
            self.open_library_dialog()
            return
        if not folder:
            return
        self.close_dialog()
        self._reload_library(resolve_library_root(Path(folder)))

    def _use_library_path(self, field: ft.TextField) -> None:
        """مسار مكتوب بيد المستخدم بدل نافذة الاختيار.

        لا يُقبل مسار لا وجود له: الرسالة تبقى في الحقل نفسه، والحوار لا
        يتحرك، فلا يبدو الضغط كأنه نجح ثم فتح مكتبة في مكان آخر.
        """
        text = (field.value or "").strip()
        if not text:
            field.error = "اكتب مسار مجلد أولاً"
            self.page.update()
            return
        path = Path(text).expanduser()
        if not path.is_dir():
            field.error = "لا يوجد مجلد بهذا المسار"
            self.page.update()
            return
        self.close_dialog()
        self._reload_library(resolve_library_root(path))

    def _reload_library(self, root: Path) -> None:
        """يفتح مكتبة في مجلد آخر ويحفظ الاختيار، أو يعيد فحص نفس المجلد."""
        root = Path(root)
        if root == self.library.root:
            # إعادة الفحص في خيط، كزرّ التحديث: قيس أنها كانت على خيط الرسم
            # بلا حوار تقدّم، وأن خطأ الفهرس كان يخرج من المعالج بلا كلمة.
            self._scan_in_thread(self._finish_library_path_rescan)
            return

        try:
            library = Library(root=root, scan_now=False)
        except (OSError, sqlite3.Error) as exc:
            # المكتبة الحالية تبقى كما هي، والحوار يعود ليبقى الطريق مفتوحاً:
            # قرص منفصل أو مجلد بلا صلاحية كتابة ليس نهاية الطريق.
            self._error(failure_text("فتح المكتبة في هذا المجلد", exc))
            self.open_library_dialog()
            return

        self.thumbs.stop()
        previous = self.library
        self.library = library
        # بلا on_failed هنا: الفشل يُسجَّل في الفهرس، والرسمة التالية لهذه
        # المكتبة تقرأ الخريطة وتعرض التحذير، فلا حاجة إلى بلاغ من هذه الشاشة.
        self.thumbs = ThumbWorker(
            library,
            on_ready=self._on_thumb_ready,
            entry_for=self._entry_for_thumb,
        )
        self.thumbs.start()
        previous.close()
        self._forget_library_state()
        self._startup_error = None
        self._failed_root = None

        note = ""
        try:
            save_library_root(root)
        except OSError as exc:
            # المكتبة مفتوحة بالفعل، فلا نلغيها لفشل الحفظ، لكن لا نخفي الفشل:
            # اختيار لا يُحفظ يعود إلى المجلد القديم عند التشغيل التالي.
            note = " لكن " + failure_text("حفظ الاختيار في الإعدادات", exc)

        self.show_library()
        if not library.data_available:
            # رفض يصل إلى الشاشة بلا استثناء: يُكتب ليُعرف أنه حدث.
            failure_log.record(
                "فتح المكتبة في مجلد", None, str(root), "لا يحتوي على مجلد Data"
            )
            self._toast(f"المجلد المختار لا يحتوي على مجلد Data.{note}", error=True)
            self.open_library_dialog()
            return
        self._start_background_scan()
        self._toast(f"تم فتح المكتبة: {library.data_dir}{note}")

    def _forget_library_state(self) -> None:
        """يمسح كل ما يشير إلى المكتبة السابقة قبل رسم الشاشة الجديدة."""
        self.selected.clear()
        self.crop_queue.clear()
        self.crop_total = 0
        self._badges.clear()
        self._card_slots.clear()
        self._thumb_failures: dict[str, str] = {}
        self.select_mode = False
        self.active_category = None
        self.current = None
        self.query = ""
