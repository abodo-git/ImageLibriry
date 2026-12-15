"""مكتبة الصور — تطبيق Flet بسيط للبحث عن الصور واستعراضها.

التشغيل:
    uv run flet run main.py
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import flet as ft

from core import (
    BASE_DIR,
    COLOUR_THRESHOLD_DEFAULT,
    Entry,
    Library,
    SingleInstance,
    describe_io_error,
    load_library_root,
    photo_count,
)
from thumbs import ThumbWorker
from ui.add import AddScreen
from ui.base import failure_text, scan_result_sentence
from ui.bulk import BulkImportScreen
from ui.crop import CropScreen
from ui.dedupe import DedupeScreen
from ui.detail import DetailScreen
from ui.library import LibraryScreen
from ui.settings import SettingsScreen
from ui.theme import (
    ACCENT,
    APP_FONT,
    BG,
    BORDER,
    CARD,
    CROP_MAX_WIDTH,
    DANGER,
    HEADER_FROM,
    HEADER_TO,
    MUTED,
    PAGE_SIZE,
    PRIMARY,
    PRIMARY_DARK,
    SEARCH_DELAY_MS,
    TEXT,
)
from ui.trash import TrashScreen

__all__ = [
    "BG",
    "CARD",
    "BORDER",
    "TEXT",
    "MUTED",
    "PRIMARY",
    "PRIMARY_DARK",
    "HEADER_FROM",
    "HEADER_TO",
    "ACCENT",
    "DANGER",
    "CROP_MAX_WIDTH",
    "PAGE_SIZE",
    "SEARCH_DELAY_MS",
    "APP_FONT",
    "ImageLibraryApp",
    "main",
]


class ImageLibraryApp(
    LibraryScreen,
    AddScreen,
    DetailScreen,
    TrashScreen,
    CropScreen,
    DedupeScreen,
    SettingsScreen,
    BulkImportScreen,
):
    """يجمع الشاشات: المكتبة، التفاصيل، الإضافة، السلة، والقص."""

    def __init__(
        self,
        page: ft.Page,
        library: Library | None = None,
        *,
        auto_scan: bool = True,
    ) -> None:
        self.page = page
        # لا نفحص القرص قبل رسم الشاشة الأولى: الفهرس يكفي للصفحة الأولى،
        # والفحص يجري بعد الظهور في خيط خلفي.
        self._startup_error: str | None = None
        self._failed_root: Path | None = None
        # مجلد المكتبة يُقرأ من إعدادات المستخدم أولاً، ثم مجلد البرنامج.
        self.library = library or self._open_library()
        self.instance_lock: SingleInstance | None = None
        self.query = ""
        self.current: Entry | None = None
        self.active_category: str | None = None
        self.hide_duplicates = False
        self.no_thumb_only = False
        self.guessed_date_only = False
        self.return_to_detail = False
        self.pending_source: Path | None = None

        # التحديد المتعدد: قائمة الانتظار للقص الجماعي، وما اختاره المستخدم
        self.selected: dict[str, Entry] = {}
        self.select_mode = False
        self.crop_queue: list[Entry] = []
        self.crop_total = 0

        # حالة الترقيم
        self._card_slots: dict[str, tuple[Entry, ft.Container, ft.Control | None]] = {}
        self._badges: dict[str, ft.Container] = {}
        self.thumbs = ThumbWorker(
            self.library,
            on_ready=self._on_thumb_ready,
            entry_for=self._entry_for_thumb,
            on_failed=self._on_thumb_failed,
        )
        self._thumb_failures: dict[str, str] = {}
        # حد التشابه اللوني: يبدأ من الافتراضي، ويغيّره المستخدم من شاشة
        # التفاصيل. يبقى في هذه الجلسة، لا في ملف إعدادات لم يطلبه أحد.
        self.colour_threshold = COLOUR_THRESHOLD_DEFAULT
        self._colour_stop = threading.Event()
        self._alert_lock = threading.Lock()
        self._alert_last = 0.0
        self._alert_pending = False
        self._loaded = 0
        self._total = 0
        self._exclude: list[str] = []
        self._search_timer: threading.Timer | None = None

        # عناصر شاشة القص
        self._crop_dims: tuple[int, int] = (1, 1)
        self._crop_source: tuple[int, int] = (1, 1)
        self._crop_start: tuple[float, float] = (0.0, 0.0)
        self.crop_rect: ft.Container | None = None
        self.selection_label: ft.Text | None = None

        self._configure_page()

        self.file_picker = ft.FilePicker()

        # الفحص الأول على مكتبة فارغة: الشاشة تقول ذلك بدل «لا توجد صور بعد»
        self.scanning = auto_scan
        self.root = ft.Container(expand=True, bgcolor=BG)
        # المستمع الذي لفّ الجذر أُزيل: التركيز يصل إلى البطاقات والتصنيفات
        # (Tab) والحلقة تُرسم، لكن KeyboardListener حول الجذر يجعل الشريط
        # الجانبي ابناً لصندوق بلا ارتفاع محكوم فينطبق على عرضه ولا يُرسم منه
        # بكسل: الشريط كله اختفى من الشاشة. الشريط الظاهر أهم من مفتاح يعمل،
        # والطريق إلى Enter/Space يحتاج غير هذا العنصر.
        self.page.add(self.root)
        self.show_library()
        if not self.library.data_available:
            # بلا مجلد بيانات لا شيء يعمل: نعرض الطريقين فوراً بدل تحذير بلا زر.
            self.open_library_dialog(first_run=True)
        self._start_colour_backfill()
        if auto_scan:
            self._start_background_scan()

    def _open_library(self) -> Library:
        """يفتح المكتبة المحفوظة، وإن تعذّر فتحها يفتح مكتبة مجلد البرنامج.

        القرص الخارجي المنفصل يجعل مجلد المكتبة غير موجود، وsqlite يرفض إنشاء
        فهرسه في مجلد غير موجود. بدل أن يسقط البرنامج عند الإقلاع، تُفتح مكتبة
        مجلد البرنامج مع تحذير يسمّي المسار الذي فشل، فيبقى للمستخدم طريق إلى
        زر اختيار المجلد بدل شاشة مغلقة.
        """
        # إعداد لا يُقرأ يعني مكتبة أخرى على الشاشة: سببه يُقال، لا يُسكت عنه.
        problems: list[str] = []
        root = load_library_root(BASE_DIR, problems=problems)
        try:
            # مهلة قصيرة عند الإقلاع: فهرس مقفل من برنامج آخر لا يجوز أن يجمّد
            # النافذة عشر ثوانٍ قبل أن تقول شيئاً.
            library = Library(root=root, scan_now=False, timeout=2)
        except (OSError, sqlite3.Error) as exc:
            if Path(root) == Path(BASE_DIR):
                raise
            self._startup_error = f"تعذر فتح المكتبة في {root}: {describe_io_error(exc)}"
            self._failed_root = Path(root)
            library = Library(root=BASE_DIR, scan_now=False, timeout=2)
            library.notices.append(
                f"{self._startup_error} — تُعرض الآن مكتبة مجلد البرنامج "
                f"({library.data_dir}). أعد المحاولة أو اختر مجلداً من الإعدادات."
            )
            return library
        for problem in problems:
            library.notices.append(problem)
        return library

    # ------------------------------------------------------------------
    # الفحص في الخلفية
    # ------------------------------------------------------------------

    def _start_colour_backfill(self) -> None:
        """يحسب البصمات اللونية الناقصة مرة واحدة في الخلف.

        المكتبة القائمة قبل وجود العمود فيها آلاف الصور: الحساب هنا لا في
        الإقلاع. ما لم تُحسب بصمته لا يظهر في التشابه، والشاشة تقول ذلك بدل
        أن يبدو «لا شيء يشبهها».
        """

        def work() -> None:
            try:
                filled = self.library.fill_missing_colours(
                    should_stop=self._colour_stop.is_set,
                    # الشريط يقول كم بقي: التحديث نفسه مهدَّأ إلى ثانيتين.
                    progress=lambda _done, _total, _name: self._queue_alerts_refresh(),
                )
            except Exception as exc:  # pragma: no cover - يعتمد على القرص
                message = failure_text("حساب بصمات الألوان", exc)
                self.on_ui_thread(lambda: self._toast(message))
                return
            self.on_ui_thread(self._queue_alerts_refresh)
            if filled:
                self.on_ui_thread(
                    lambda: self._toast(f"حُسبت بصمة الألوان لـ{photo_count(int(filled))}")
                )

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة بلا خيوط: لا شيء يمنع الشاشة
            return
        runner(work)

    def _start_background_scan(self) -> None:
        """يفحص Data بعد ظهور الشاشة، بدل تعطيل الإقلاع على آلاف الملفات."""
        self.scanning = True
        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            self.library.scan()
            self._build_search_index()
            self.show_library()
            return
        runner(self._background_scan)

    def _background_scan(self) -> None:
        try:
            added = self.library.scan()
            built = self._build_search_index()
        except Exception as exc:  # pragma: no cover - خيط خلفي
            message = failure_text("فحص المجلد", exc)
            self.on_ui_thread(lambda: self._error(message))
            return
        report = self.library.last_scan
        self.on_ui_thread(lambda: self._finish_background_scan(added, built, report))

    def _finish_background_scan(self, added: int, built: int | None, report) -> None:
        """ما يلمس الشاشة بعد الفحص، على خيط الواجهة."""
        self.scanning = False
        self._refresh_after_background(added, report)
        if report is not None and report.trouble:
            self._toast(report.trouble)
        if built is not None:
            self._toast(f"فهرس البحث جاهز: {photo_count(built)}")

    def _build_search_index(self) -> int | None:
        """يبني فهرس البحث مرة واحدة، قائلاً ما يفعله وبكم صورة.

        يقع بعد الفحص حتى يشمل الصور المضافة الآن، وفي الخيط نفسه حتى لا يتجمد
        الإقلاع. مكتبة مفهرسة تعود فوراً بلا رسالة.
        """
        if not self.library.needs_search_index:
            return None
        self._toast("جارٍ بناء فهرس البحث…")
        return self.library.ensure_search_index()

    def _refresh_after_background(self, added: int, report=None) -> None:
        """يحدّث شاشة المكتبة من خيط خلفي دون سحب الشاشة من المستخدم.

        ونتيجة الفحص تُقال بالجملة المشتركة نفسها التي تقولها الشاشة
        والإعدادات (``scan_result_sentence``): كانت هنا صيغة ثانية للخبر نفسه
        نجت لأن حارس الشكل الواحد كان يقرأ ``ui/`` وحدها، فبقي في الإقلاع
        خبر بصيغة أُزيلت من الشاشة.
        """
        if self.current is None:
            self.show_library()
        if added:
            self._toast(scan_result_sentence(added, report))

    # ------------------------------------------------------------------
    # إعداد الصفحة
    # ------------------------------------------------------------------


def close_window(page: ft.Page) -> None:
    """يغلق النافذة من معالج زر.

    ``Window.close`` في Flet دالة غير متزامنة: نداؤها بلا انتظار يبني كائناً
    ويُسقطه، فلا تُغلق النافذة ولا يُقال شيء. وهذا ما كان يقع في زر «إغلاق»
    في حوار «البرنامج يعمل بالفعل»: زر لا يفعل ما اسمه. الأمر يُسلَّم إلى
    الحلقة التي تملكه.
    """
    runner = getattr(page, "run_task", None)
    if runner is not None:
        runner(page.window.close)


def already_running_dialog(page: ft.Page) -> ft.AlertDialog:
    """حوار النسخة الثانية: يقول السبب، وله زر يُغلق فعلاً."""
    return ft.AlertDialog(
        modal=True,
        title=ft.Text("البرنامج يعمل بالفعل"),
        content=ft.Text(
            "هناك نافذة أخرى من مكتبة الصور مفتوحة على هذا المجلد. "
            "أغلقها أولاً حتى لا يكتب برنامجان في الفهرس نفسه."
        ),
        actions=[
            ft.FilledButton(
                "إغلاق",
                on_click=lambda _event: close_window(page),
            )
        ],
    )


def startup_failure_dialog(page: ft.Page, reason: str) -> ft.AlertDialog:
    """حوار فشل الإقلاع: يقول السبب بدل نافذة لا تقول شيئاً."""
    return ft.AlertDialog(
        modal=True,
        title=ft.Text("تعذّر فتح المكتبة"),
        content=ft.Text(
            f"{reason}\n\nأغلق البرامج الأخرى التي تستخدم الفهرس، ثم أعد فتح البرنامج.",
            size=12,
        ),
        actions=[
            ft.FilledButton(
                "إغلاق",
                on_click=lambda _event: close_window(page),
            )
        ],
    )


def main(page: ft.Page) -> None:
    """نقطة الدخول: قفل نسخة واحدة ثم التطبيق."""
    lock = SingleInstance(BASE_DIR / ".imagelib.lock")
    if not lock.acquire():
        page.title = "مكتبة الصور"
        page.show_dialog(already_running_dialog(page))
        return
    try:
        app = ImageLibraryApp(page)
    except Exception as exc:  # noqa: BLE001 - نافذة بلا كلمة أسوأ من حوار يقول السبب
        # قيس (07:19): فشل قراءة الفهرس أثناء بناء الشاشة كان يرفع من هنا
        # ويترك نافذة بمحتوى ناقص ولا كلمة — أسوأ لحظة يفشل فيها شيء. والالتقاط
        # ``Exception`` لأن هذا آخر حدّ: أي خطأ هنا يعني نافذة لا تقول شيئاً.
        page.title = "مكتبة الصور"
        page.show_dialog(startup_failure_dialog(page, failure_text("فتح المكتبة", exc)))
        lock.release()
        return
    app.instance_lock = lock


if __name__ == "__main__":
    import sys

    # فحص تحميل قارئ HEIC داخل النسخة المجمّعة، قبل أن تُفتح أي نافذة.
    if "--check-tk" in sys.argv:
        import tk_check

        raise SystemExit(tk_check.run(sys.argv))
    if "--check-heic" in sys.argv:
        import heic_check

        raise SystemExit(heic_check.run(sys.argv))
    # قبل أول لمس للشاشة: بدونه يقرأ ويندوز المقاسات منطقية والتقاط يفشل.
    import capture

    capture.set_dpi_awareness()
    ft.run(main)
