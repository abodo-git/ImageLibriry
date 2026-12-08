"""مجلد المكتبة: إنشاؤه أول مرة، وتغييره لاحقاً، وحفظ الاختيار خارج المكتبة.

المشكلة التي يحلّها هذا الملف: البرنامج كان يفترض أن مجلد Data موجود بجواره،
فإن غاب لا يجد المستخدم باباً يدخل منه: تحذير أحمر بلا زر. الآن يُعرض المسار
الفعلي، ويُعرض إنشاء المجلد أو اختيار مجلد آخر، ويُحفظ الاختيار في ملف
إعدادات خارج المكتبة (``core.settings_file``) حتى لا يضيع مع المجلد الذي
يصفه. ومن يفتح مجلد مكتبة قائماً يجد فهرسه كما هو، لا مكتبة فارغة.
"""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
from pathlib import Path

import flet as ft

from core import (
    HASH_SAMPLE,
    Library,
    count_images_in,
    photo_count,
    preview_count,
    resolve_library_root,
    save_library_root,
    settings_file,
)
from thumbs import ThumbWorker
from ui.base import ScreenBase, failure_text
from ui.labels import size_label
from ui.theme import ACCENT, MUTED, TEXT

# أقل مدة بين تحديثي عدد إعادة القراءة: العدد يتغيّر مع كل صورة
RESCAN_STATUS_MS = 150


class SettingsScreen(ScreenBase):
    """حوار مجلد المكتبة: عرض المسار، إنشاء، اختيار، وحفظ الاختيار."""

    def open_library_dialog(self, *, first_run: bool = False) -> None:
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
                on_click=lambda _event: self.page.pop_dialog(),
            )
        )

        self.page.show_dialog(
            ft.AlertDialog(
                modal=first_run,
                title=ft.Text("مجلد المكتبة"),
                content=ft.Column(lines, tight=True, spacing=10),
                actions=actions,
            )
        )

    def _clear_previews(self, _event) -> None:
        """يحذف المعاينات المؤقتة: تُبنى عند الطلب، فحذفها لا يفقد صورة."""
        count, size = self.library.clear_previews()
        self.page.pop_dialog()
        self.open_library_dialog()
        self._toast(f"حُذفت {preview_count(count)} وتحرّر {size_label(size)}")

    def _rescan_from_disk(self, _event) -> None:
        """القراءة الكاملة: تتجاهل قياس الحجم والتاريخ، وهو قياس يكذب أحياناً."""
        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            self._rescan_now()
            return
        self.page.pop_dialog()
        # مئة ألف صورة تعني قراءة جيجابايتات: العمل يمشي في خيط، والإيقاف
        # متاح بين صورة وأخرى، وما فُحص يُحفظ.
        stop = threading.Event()
        status = ft.Text("جارٍ إعادة قراءة كل الصور من القرص…", size=12, color=MUTED)
        self.page.show_dialog(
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
                            "العدد يعني ما قُرئ من صور الفهرس، لا ما سيبقى بعد الانتهاء.",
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
        status.value = f"قُرئت {photo_count(done)} من {photo_count(total)} في الفهرس"
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.page.update()

    def _finish_rescan(self, report, error: str) -> None:
        """إغلاق حوار القراءة وقول نتيجتها على خيط الواجهة."""
        self.page.pop_dialog()
        if report is None:
            self._error(error)
            return
        self.show_library()
        if report.cancelled:
            self._toast(
                f"أُوقفت إعادة القراءة بعد {photo_count(report.checked)}"
                f" من {photo_count(report.planned)}. أعدها لإكمال الباقي"
            )
        elif report.changed:
            # «تغيّر المحتوى» ادّعاء عن الملف كله، والمقارنة أول 128 كيلوبايت:
            # تُقال المسافة المفحوصة حتى لا يُفهم الرقم أكبر مما هو.
            self._toast(
                f"أُعيدت القراءة: تغيّر محتوى {photo_count(report.changed, accusative=True)}"
                f" في أول {size_label(HASH_SAMPLE)} من كل صورة، وتُبنى مصغراتها من جديد"
            )
        elif report.added:
            self._toast(f"أُعيدت القراءة: أضيفت {photo_count(report.added)}")
        else:
            self._toast(
                f"أُعيدت القراءة: قورن أول {size_label(HASH_SAMPLE)} من"
                f" {photo_count(report.checked)}، ولم يتغيّر منها شيء"
            )

    def _retry_library(self, root: Path) -> None:
        """يعيد فتح المكتبة التي فشل فتحها بعد أن يزول السبب."""
        self.page.pop_dialog()
        self._reload_library(root)

    def _create_library_folder(self, _event) -> None:
        """ينشئ Data في المسار المتوقع ثم يعيد فحص المكتبة."""
        target = self.library.data_dir
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._error(failure_text("إنشاء المجلد", exc))
            return
        self.page.pop_dialog()
        self._reload_library(self.library.root)
        self._toast(f"أُنشئ مجلد البيانات: {target}")

    def _import_root_photos(self, _event) -> None:
        """مجلد فيه صور ولا Data فيه: تُنشأ Data وتُستورد صوره بدل مكتبة فارغة.

        هذا الطريق هو ما كان ينقص: من اختار مجلد صوره من زر مجلد المكتبة كان
        يحصل على Data فارغ وصفر صور، ويظن أن البرنامج لم يرَ صوره.
        """
        self.page.pop_dialog()
        try:
            self.library.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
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
        except Exception as exc:  # pragma: no cover - يعتمد على البيئة
            self._error(failure_text("فتح منتقي المجلدات", exc))
            return
        if not folder:
            return
        self.page.pop_dialog()
        self._reload_library(resolve_library_root(Path(folder)))

    def _reload_library(self, root: Path) -> None:
        """يفتح مكتبة في مجلد آخر ويحفظ الاختيار، أو يعيد فحص نفس المجلد."""
        root = Path(root)
        if root == self.library.root:
            added = self.library.scan()
            if self.library.data_available:
                self._startup_error = None
                self._failed_root = None
            self.show_library()
            if not self.library.data_available:
                # ما زال غير متاح: نعيد الحوار ليبقى الطريق مفتوحاً.
                self.open_library_dialog()
            elif added:
                self._toast(f"تم التحديث: أضيفت {photo_count(added)}")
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
            self._toast(f"المجلد المختار لا يحتوي على مجلد Data.{note}", error=True)
            self.open_library_dialog()
            return
        self._start_background_scan()
        self._toast(f"تم فتح المكتبة: {library.data_dir}{note}")

    def _forget_library_state(self) -> None:
        """يمسح كل ما يشير إلى المكتبة السابقة قبل رسم الشاشة الجديدة."""
        self.selected.clear()
        self.crop_queue.clear()
        self._badges.clear()
        self._card_slots.clear()
        self._thumb_failures: dict[str, str] = {}
        self.select_mode = False
        self.active_category = None
        self.current = None
        self.query = ""
