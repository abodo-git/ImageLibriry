"""استيراد مجلد كامل: اختيار، تأكيد، تقدّم، وإلغاء.

الاستيراد نفسه في ``core.Library.import_folder``: هذه الطبقة تعرضه فقط.
القاعدة التي تحكمها: مجلد من آلاف الصور نسخ طويل، ونافذة تتجمد أثناءه هي
نفس عطل الإقلاع الذي أُصلح. لذلك النسخ في خيط، والتقدّم يظهر، والإلغاء يقع
بين صورة وأخرى.
"""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from pathlib import Path

import flet as ft

from core import ImportReport, photo_count, progress_count
from ui.base import ScreenBase, failed_name, failure_text, rtl_progress_bar
from ui.labels import files_label
from ui.theme import ACCENT, DANGER, MUTED, TEXT


class BulkImportScreen(ScreenBase):
    """حوار استيراد مجلد، وشريط تقدّم، وإلغاء."""

    def open_import_dialog(self, _event=None) -> None:
        """يفتح حوار استيراد مجلد، ويقول سبب تعذّره بدل زرّ بلا أثر."""
        try:
            self._open_import_dialog(_event)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار الاستيراد", exc))

    def _open_import_dialog(self, _event=None) -> None:
        # سطر داخل الحوار يظهر حين لا يفتح المنتقي. رسالة في نافذة أخرى تحت
        # هذا الحوار المفتوح لا يراها أحد، فيبدو الزر كأنه لا يفعل شيئاً.
        self._import_pick_note = ft.Text("", size=12, color=DANGER)
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text("استيراد مجلد"),
                content=ft.Column(
                    [
                        ft.Text(
                            "اختر مجلداً، وسيُستورد كل ما فيه من صور، مع مجلداته الفرعية، "
                            "داخل تصنيف يحمل اسم المجلد. الصور الموجودة بالفعل تُتخطّى.",
                            size=12,
                        ),
                        self._import_pick_note,
                    ],
                    tight=True,
                    spacing=10,
                ),
                actions=[
                    ft.FilledButton(
                        "اختيار مجلد",
                        icon=ft.Icons.FOLDER_OPEN,
                        on_click=self._pick_import_folder,
                        style=self._button_style(ACCENT, text_color="#1F2937"),
                    ),
                    ft.TextButton(
                        "إلغاء",
                        on_click=lambda _event: self.close_dialog(),
                    ),
                ],
            )
        )

    async def _pick_import_folder(self, _event) -> None:
        try:
            folder = await self.file_picker.get_directory_path(
                dialog_title="اختر مجلد الصور"
            )
        except Exception as exc:  # pragma: no cover - يعتمد على البيئة
            # النصّ الخام في سجل الفشل (failure_text يكتبه)، والجملة القصيرة
            # في الحوار نفسه: ضغط لا يترك أثراً يُقرأ كزر معطّل.
            failure_text("فتح منتقي المجلدات", exc)
            self._say_picker_failed()
            return
        if not folder:
            return
        self.close_dialog()
        self._start_import(Path(folder))

    def _say_picker_failed(self) -> None:
        """يقول داخل الحوار إن المنتقي لم يفتح، بدل ضغط يبدو بلا أثر."""
        note = getattr(self, "_import_pick_note", None)
        if note is None:
            return
        note.value = "تعذّر فتح منتقي المجلدات. جرّب مرة أخرى."
        with contextlib.suppress(Exception):
            note.update()

    def _start_bulk_add(self, paths: list[Path]) -> None:
        """عدة صور مختارة معاً: نسخ في الخيط، وتقدّم، وملخّص واحد.

        منتقي الملفات كان يعود بملف واحد (allow_multiple=False)، فكان المستخدم
        يضيف صوره واحدة واحدة. هذا المسار يعطي كل ملف ما تعطيه إضافة الواحدة.
        """
        self._import_stop = threading.Event()
        self._import_bar = rtl_progress_bar(0)
        self._import_status = ft.Text("جارٍ إضافة الصور …", size=12, color=MUTED)
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("إضافة صور"),
                content=ft.Column(
                    [
                        ft.Text(files_label(len(paths)), size=12, color=TEXT),
                        self._import_bar,
                        self._import_status,
                    ],
                    tight=True,
                    spacing=12,
                ),
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
                        on_click=lambda _event: self._cancel_import(),
                    )
                ],
            )
        )
        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            self._run_bulk_add(paths)
        else:
            runner(self._run_bulk_add, paths)

    def _run_bulk_add(self, paths: list[Path]) -> None:
        stop = self._import_stop
        before = self._photos_in_library()
        try:
            report = self.library.import_files(
                paths,
                progress=self._import_progress,
                should_stop=stop.is_set if stop is not None else None,
            )
        except Exception as exc:  # pragma: no cover - خطأ غير متوقع في خيط
            message = failure_text("إضافة الصور", exc)
            self.on_ui_thread(lambda: self._finish_import_error(message, before))
            return
        self.on_ui_thread(lambda: self._finish_import(report))

    def _start_import(self, source: Path, *, allow_own_folder: bool = False) -> None:
        """يفتح حوار التقدّم ثم ينسخ في خيط منفصل، فلا تتجمد النافذة."""
        self._import_stop = threading.Event()
        self._import_bar = rtl_progress_bar(0)
        self._import_status = ft.Text("جارٍ فحص المجلد …", size=12, color=MUTED)
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("استيراد مجلد"),
                content=ft.Column(
                    [
                        ft.Text(str(source), size=12, color=TEXT, selectable=True),
                        self._import_bar,
                        self._import_status,
                    ],
                    tight=True,
                    spacing=12,
                ),
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
                        on_click=lambda _event: self._cancel_import(),
                    )
                ],
            )
        )
        self._import_own_folder = allow_own_folder
        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            self._run_import(source)
        else:
            runner(self._run_import, source)

    def _cancel_import(self) -> None:
        if self._import_stop is not None:
            self._import_stop.set()
        if self._import_status is not None:
            self._import_status.value = "جارٍ الإيقاف بعد الصورة الحالية …"
            # النصّ تحسين لا شرط: الإيقاف وقع بضبط العلم، ولو أُغلقت النافذة
            # فليس في فشل الرسم ما يستحق أن يُقال أو أن يُوقف الإيقاف.
            with contextlib.suppress(Exception):
                self.page.update()

    def _import_counting(self, found: int) -> None:
        """مرحلة الفحص: الرقم يتحرك بينما يمشي البرنامج في الشجرة.

        شريط بلا رقم على مجلد من آلاف الصور يبدو كنافذة توقفت، والفرق بين
        شريط ساكن ورقم يزيد هو الفرق بين "عالق" و"يعمل".
        """
        def draw() -> None:
            if self._import_bar is None or self._import_status is None:
                return
            stop = getattr(self, "_import_stop", None)
            if stop is not None and stop.is_set():
                # سطر «جارٍ الإيقاف …» كتبه ``_cancel_import``؛ نداء فحص بعده
                # يمحوه ويعيد «جارٍ الفحص: N» فتُقرأ وقفةٌ كأنها لم تُطلب.
                return
            self._import_bar.value = None
            self._import_status.value = f"جارٍ الفحص: {files_label(found)} وجدتها …"
            with contextlib.suppress(Exception):  # pragma: no cover - أُغلقت
                self.page.update()

        self.on_ui_thread(draw)

    def _import_progress(self, done: int, total: int, name: str) -> None:
        """يُنادى من خيط النسخ: الشريط يتقدّم، والنص يقول ما يجري الآن."""
        def draw() -> None:
            if self._import_bar is None or self._import_status is None:
                return
            stop = getattr(self, "_import_stop", None)
            if stop is not None and stop.is_set():
                return
            self._import_bar.value = (done / total) if total else None
            self._import_status.value = progress_count(done, total) + (
                f" — {name}" if name else ""
            )
            with contextlib.suppress(Exception):  # pragma: no cover - أُغلقت
                self.page.update()

        self.on_ui_thread(draw)

    def _run_import(self, source: Path) -> None:
        allow_own_folder = getattr(self, "_import_own_folder", False)
        stop = self._import_stop
        # العدّ قبل العمل: الفشل يجب أن يقول كم صورة وصلت قبله.
        before = self._photos_in_library()
        try:
            report = self.library.import_folder(
                source,
                progress=self._import_progress,
                counting=self._import_counting,
                should_stop=stop.is_set if stop is not None else None,
                allow_own_folder=allow_own_folder,
            )
        except ValueError as exc:
            message = str(exc)
            self.on_ui_thread(lambda: self._finish_import_error(message, before))
            return
        except Exception as exc:  # pragma: no cover - خطأ غير متوقع في خيط
            message = failure_text("الاستيراد", exc)
            self.on_ui_thread(lambda: self._finish_import_error(message, before))
            return
        self.on_ui_thread(lambda: self._finish_import(report))

    def _photos_in_library(self) -> int | None:
        """عدد الصور في المكتبة الآن، أو ``None`` إن تعذّر عدّه.

        ``None`` لا يعني صفراً: يعني أن العدّ لم يقع، فلا يُبنى عليه رقم.
        """
        with contextlib.suppress(Exception):
            return self.library.count("ok")
        return None

    def _photos_arrived_since(self, before: int | None) -> int:
        if before is None:
            return 0
        now = self._photos_in_library()
        if now is None:
            return 0
        return max(0, now - before)

    def _finish_import_error(self, message: str, before: int | None = None) -> None:
        """الفشل يقول ما وقع قبله: الصور التي وصلت ليست ضائعة ولا مسكوتاً عنها.

        كان الحوار يُغلق، والشاشة لا تُحدَّث، والسطر يقول السبب وحده: من استورد
        خمسين صورة فوصلت عشرون ثم انقطع، رأى رسالة فشل وشاشة قديمة، ولم يعرف
        أن عشرين صورة في مكتبته. والقاعدة نفسها التي تحكم الإيقاف: الرقم يُقال،
        والشاشة تُحدَّث ليرى ما وصل.
        """
        self.close_dialog()
        arrived = self._photos_arrived_since(before)
        if arrived:
            with contextlib.suppress(Exception):
                # الرسم تحسين لا شرط: فشله لا يمحو الرسالة التي تشرح ما جرى.
                self.show_library()
            message = (
                f"{message} وقد أُضيفت {photo_count(arrived)} قبل التوقّف،"
                " وهي في المكتبة الآن."
            )
        self._error(message)

    def _finish_import(self, report: ImportReport) -> None:
        """إغلاق الحوار وقول الملخّص على خيط الواجهة."""
        self.close_dialog()
        self.show_library()
        self._toast(self._import_summary(report))

    @staticmethod
    def _import_summary(report: ImportReport) -> str:
        """ملخّص الاستيراد: المُضاف، والمُتخطّى الموجود، والفاشل، والإلغاء."""
        parts: list[str] = []
        done = report.added + report.skipped + report.failed
        if report.cancelled or report.disk_full:
            # الإيقاف يقول أين وقف: "بعد 3 من 40" تُطمئن أن العمل لم يُهدر،
            # و"أُوقف الاستيراد" وحدها تتركه لا يعرف كم بقي.
            if report.planned and done < report.planned:
                head = (
                    f"أُوقف الاستيراد بعد {photo_count(done, accusative=True)}"
                    f" من {photo_count(report.planned, accusative=True)}"
                )
            else:
                head = "أُوقف الاستيراد"
            if report.disk_full:
                head += ": القرص ممتلئ"
            parts.append(head)
        if report.added:
            parts.append(f"أُضيفت {photo_count(report.added)}")
        else:
            parts.append("لم تُضف صور")
        if report.skipped:
            # المثنى يخالف غيره في آخر الصفة، فلا يصلح له قالب واحد
            if report.skipped == 2:
                parts.append("تُخطّيت صورتان موجودتان بالفعل")
            else:
                parts.append(f"تُخطّيت {photo_count(report.skipped)} موجودة بالفعل")
        if report.failed:
            reason = f": {report.failure}" if report.failure else ""
            # اسم أول ملف فشل: «تعذّر استيراد 3» تتركه يفتح المجلد ليعرف أيّها.
            first = f"، أوّلها «{failed_name(report)}»" if report.failure_name else ""
            parts.append(f"تعذّر استيراد {photo_count(report.failed)}{reason}{first}")
        if report.unsupported:
            # الصيغة تُسمّى بامتدادها لا برقمها: «تُخطّيت 3» لا تدلّ على ما
            # يحوّله، و«صيغ لا يقرأها البرنامج» بلا اسم تتركه يجرّب الملفات
            # واحداً واحداً ليعرف أيّها. ولكل صيغة جملتها، فقد تكونان اثنتين.
            for suffix, count in sorted(report.unsupported.items()):
                parts.append(
                    f"تُخطّيت {photo_count(count)} بصيغة {suffix} لا يقرأها البرنامج"
                )
        if report.disk_full:
            parts.append(
                "فرّغ مساحة على القرص ثم أعد الاستيراد لإكمال الباقي،"
                " فالموجود يُتخطّى"
            )
        elif report.cancelled:
            # المخرج: الاستيراد الثاني يتخطّى الموجود، فإعادة الاختيار تُكمل
            # الباقي ولا تكرّره.
            parts.append("أعد الاستيراد لإكمال الباقي، فالموجود يُتخطّى")
        return "، ".join(parts)
