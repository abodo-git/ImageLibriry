"""شاشة المكتبة: الشبكة المترقّمة، البحث، الشريط الجانبي، والبطاقات."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import flet as ft

import capture
import failure_log
import recorder
from core import (
    DATE_SOURCE_MTIME,
    DATE_SOURCE_NAME,
    READ_ONLY_NOTICE,
    CategoryNode,
    ColourTool,
    Entry,
    category_count,
    copy_report_text,
    describe_io_error,
    event_count,
    format_date_ltr,
    group_count,
    isolate_ltr,
    isolate_rtl,
    load_setting,
    parse_date_input,
    parse_timestamp,
    path_example,
    photo_count,
    picture_source,
    progress_count,
    result_count,
    run_batch,
    save_setting,
)
from ui.base import (
    GONE_FILE,
    ScreenBase,
    failure_text,
    file_is_there,
    gone_batch_text,
    photo_label,
    scan_result_sentence,
    stopped_before_any,
)
from ui.base import failed_name as _failed_name
from ui.capture_flow import CaptureFlow
from ui.colour_tool import ColourPickFlow, ColourToolView
from ui.justified import AspectCache, JustifiedRow, pack_rows
from ui.labels import card_date, files_label, photo_verb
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

# تحته تصير أزرار الترويسة الثانوية أيقونات: خمسة أسماء مع العنوان لا تتسع
# في أقل نافذة يسمح بها البرنامج (920).
HEADER_NARROW_WIDTH = 1080

# ارتفاع شرح البطاقة: سطران (الاسم والتاريخ) مع الحشو والفراغ بينهما.
# ثابت لأن خلية الشبكة ثابتة الارتفاع، والمصغرة هي التي تتمدد لتملأ الباقي،
# فلا يدفع الشرحُ الحدَّ السفلي للبطاقة ولا يُقص سطره الثاني.
CARD_CAPTION_HEIGHT = 62

# أقل مدة بين تحديثين لشريط التحذيرات أثناء تجهيز المصغرات: كل دفعة تغيّر
# الرقم، وإعادة البناء مع كل صورة تُثقل الواجهة بلا فائدة.
ALERT_REFRESH_SECONDS = 2.0

# سقف رسائل الجلسة على الشريط: ثلاث تُعرض، وما زاد يُطوى في سطر يقول كم بقي
# وزر يفتحه. والقائمة نفسها تُحفظ بعشرين، يُسقط الأقدم منها: جلسة طويلة لا
# يجوز أن تحوّل الشريط إلى جدار نص يضيع فيه المهم.
# شريط التحذيرات: أشدّها أولاً، وبحدّ ارتفاع لا ينمو بعده.
# ثلث النافذة سقفاً: الشريط يأخذ مساحة الشبكة، وشريط يأخذ نصف الشاشة عند أسوأ
# حالة هو نفسه عيب الشبكة الذي نطارده. وما زاد عن السقف يُمرَّر داخل الشريط،
# فلا تُخفى معلومة ولا يُدفن خبر مهم تحت ثلاثة أخبار عادية.
ALERTS_STRIP_SHARE = 3
ALERTS_STRIP_MIN = 120
ALERTS_STRIP_FALLBACK = 240
ALERT_ROW_HEIGHT = 48
ALERT_WITH_DETAIL_HEIGHT = 74
EVENT_ALERTS_SHOWN = 3
EVENT_ALERTS_KEPT = 20


class EventNotice(NamedTuple):
    """حدث جلسة: نصه وشدّته.

    الشدّة ليست لوناً فقط: تحمل أيقونة مختلفة كذلك، لأن من لا يفصل الأحمر من
    الأزرق عليه أن يفرّق بين «نُقل ملف» و«ما كان في الفهرس وحده لم يعد معروضاً».
    """

    text: str
    danger: bool = False


# أسباب الفشل التي ترفعها PIL والمكتبة القياسية على مسار فك ترميز صورة.
# ما ليس هنا يبقى غير معروف في الجملة، ونصه الخام يظهر في تلميح البطاقة.
REASONS = (
    ("cannot identify image file", "الملف ليس صورة يمكن قراءتها"),
    ("image file is truncated", "الملف ناقص أو تالف"),
    ("Truncated File", "الملف ناقص أو تالف"),
    ("decoder error", "الملف تالف ولا يمكن فك ترميزه"),
    ("cannot write mode", "صيغة الصورة غير مدعومة"),
    ("Permission denied", "لا صلاحية لقراءة الملف"),
    ("No space left", "لا مساحة على القرص"),
    ("No such file", "الملف غير موجود في مكانه"),
    ("Is a directory", "المسار مجلد لا ملف"),
    ("Too many open files", "عدد الملفات المفتوحة بلغ الحد"),
    ("Input/output error", "خطأ في قراءة القرص"),
    ("Unable to allocate", "ذاكرة غير كافية لقراءة الصورة"),
    ("لم تُصنع المصغرة", "لم تُصنع المصغرة"),
)


def ltr(text: str) -> str:
    """نص لاتيني معزول بعلامتي اتجاه، فلا يقلب ترتيب جملة عربية حوله.

    المسار أو المعرّف في منتصف جملة عربية يعيد ترتيب الكلمات حوله، فتبدو
    الجملة مبعثرة. القاعدة نفسها في ``isolate_ltr``، ومنها علامة LRM بعد
    كل فاصل كي لا ينزلق اسم يبدأ بأرقام أمام مجلد عربي.
    """
    return isolate_ltr(text)


def missing_files_phrase(count: int) -> str:
    """كم ملفاً غائباً، بصيغة عربية صحيحة وبأرقام لاتينية.

    الملف ليس الصورة: «صورتان غائبتان» تقول إن الصورتين ذهبتا، والمقصود أن
    ملفَيهما ليسا في مكانهما والفهرس يحتفظ ببياناتهما.
    """
    if count == 1:
        return "ملف واحد غائب"
    if count == 2:
        return "ملفان غائبان"
    # الصيغة من دالة العدّ لا مكتوبة هنا: الفحص في test_arabic_counts يرفض
    # رقماً ملتصقاً بمعدود في نصّ ظاهر، وهو محقّ.
    if count <= 10:
        return f"{files_label(count)} غائبة"
    return f"{files_label(count)} غائباً"


def elide_middle(text: str | None, limit: int = 72) -> str:
    """يختصر مساراً طويلاً من أوله، ويُبقي المجلد واسم الملف.

    الجذر هو الجزء الذي يعرفه المستخدم سلفاً، والمجلد هو الذي يقول أين
    الصورة. القطع من الوسط كان يُبقي الجذر ويرمي المجلد، فيصير السطر عنواناً
    لا مكاناً. النقاط في الأول تقول إن ما قبلها حُذف، والتلميح يحمل المسار
    كاملاً.

    الفاصل يُبحث عنه بالفاصلين معاً: على ويندوز المسار بشرطة معكوسة، وقطع
    على "/" وحده كان سيعدّ المسار كله اسماً واحداً.
    """
    if not text:
        return ""
    if len(text) <= limit:
        return text
    cut = max(text.rfind("/"), text.rfind("\\"))
    name = text[cut + 1 :]
    if not name:
        # مسار ينتهي بفاصل: لا اسم ملف يُحفظ، فنقطعه عند الحد بنقاط
        return f"{text[:limit]}\u2026"
    separator = text[cut] if cut >= 0 else "/"
    parts = [part for part in re.split(r"[/\\]", text[:cut]) if part]
    tail = separator + name
    while parts and len("\u2026" + separator + parts[-1] + tail) <= limit:
        tail = separator + parts.pop() + tail
    return f"\u2026{tail}"


def reason_text(error: str) -> str | None:
    """سبب فشل المصغرة بالعربية، أو None إذا لم يكن من الأسباب المعروفة."""
    for needle, arabic in REASONS:
        if needle in error:
            return arabic
    return None


THUMB_FIT_COVER = "cover"
THUMB_FIT_JUSTIFIED = "justified"
THUMB_FIT_BLUR = "blur"
THUMB_FITS = (THUMB_FIT_COVER, THUMB_FIT_JUSTIFIED, THUMB_FIT_BLUR)

# ارتفاع الصف الهدف في الوضع المبرَّر، والمسافة بين الصور.
JUSTIFIED_TARGET_HEIGHT = 190.0
JUSTIFIED_GAP = 8.0
# ما يأخذه إطار الصفحة والشريط الجانبي من عرض النافذة، مقيس من الرسمة.
GRID_CHROME = 64.0


class _BlurMedia:
    """إطار البطاقة في الوضع الكامل: صورة كاملة أمام نسخة مموّهة منها.

    عامل المصغرات يعامل إطار البطاقة كأنه حاوية واحدة: يبدّل ``image`` حين
    تجهز المصغرة، ويكتب ``bgcolor`` و``content`` حين تفشل. في هذا الوضع
    الإطار اثنان (خلفية وصورة)، فهذا الوسيط يحفظ للعامل عقده بدل أن يُلمس
    العامل نفسه في كل وضع عرض.
    """

    def __init__(self, stack: ft.Stack, background: ft.Container, picture: ft.Container) -> None:
        self.stack = stack
        self.background = background
        self.picture = picture

    @property
    def image(self):
        return self.picture.image

    @image.setter
    def image(self, value) -> None:
        self.picture.image = value
        self.background.image = value

    @property
    def bgcolor(self):
        return self.picture.bgcolor

    @bgcolor.setter
    def bgcolor(self, value) -> None:
        self.picture.bgcolor = value

    @property
    def alignment(self):
        return self.picture.alignment

    @alignment.setter
    def alignment(self, value) -> None:
        self.picture.alignment = value

    @property
    def content(self):
        return self.picture.content

    @content.setter
    def content(self, value) -> None:
        self.picture.content = value

    def set_source(self, source: str) -> None:
        """الصورة كاملة أمام خلفيتها المموّهة: لكل واحدة ملؤها المناسب."""
        self.picture.image = ft.DecorationImage(src=source, fit=ft.BoxFit.CONTAIN)
        self.background.image = ft.DecorationImage(src=source, fit=ft.BoxFit.COVER)

    def update(self) -> None:
        self.stack.update()


class LibraryScreen(ScreenBase):
    """شاشة المكتبة: الشبكة المترقّمة، البحث، الشريط الجانبي، والبطاقات."""

    # حالة يضبطها التطبيق عند الإنشاء: أسباب فشل المصغرات، وتهدئة تحديث
    # شريط التحذيرات أثناء عمل العامل في الخلفية.
    _thumb_failures: dict[str, str]
    # نافذة مقارنة الألوان: تُفتح مرة وتبقى ما دامت مفتوحة، وتُنسى عند إغلاقها.
    _colour_tool: ColourToolView | None = None
    _alert_lock: threading.Lock
    _alert_last: float
    _alert_pending: bool

    def show_library(self, restore: bool = True) -> None:
        """يبني شاشة المكتبة، ويقول سبب تعذّر ذلك بدل شاشة صامتة.

        البناء يقرأ الفهرس في عشرات المواضع، وأي فشل قراءة كان يخرج من
        المعالج ويترك الشاشة القديمة كما هي بلا كلمة — قيس (07:40) على
        ``summary_counts``: الاستثناء خرج، ولم تُقل كلمة، والشجرة القديمة باقية
        (``same_content=True``). فالمستخدم يرى شاشة لا تتغيّر ولا تقول لماذا.
        """
        try:
            self._show_library(restore)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("رسم شاشة المكتبة", exc))

    def _show_library(self, restore: bool = True) -> None:
        """جسم البناء: ``show_library`` هو الباب المحروس عليه.

        ``restore=False`` لتغيير ما يُعرض (مجلد آخر، بحث آخر): ذاك موضع جديد،
        لا عودة إلى موضع قديم.
        """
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
            # لوحة المفاتيح: الحقل أول موقف، فمن يفتح المكتبة يكتب فوراً بلا
            # نقرة، وEnter ينفّذ البحث بدل انتظار المؤقّت. حلقة التركيز تأتي
            # من حدود الحقل نفسها (_input_border) فلا تحتاج زينة ثانية.
            autofocus=True,
            on_submit=lambda _event: self._apply_search(),
            # حقل الكتابة ينسى فعل التركيز السابق: Enter هنا يُنفّذ البحث،
            # وSpace يكتب فراغاً، فلا يعمل زرّ من موضع آخر تحت الكتابة.
            on_focus=lambda _event: setattr(self, "_focus_action", None),
        )

        if not hasattr(self, "aspects"):
            self.aspects = AspectCache()
        self._sync_fit_wanted()
        if self._thumb_fit() == THUMB_FIT_JUSTIFIED:
            # الصفوف المبرَّرة تحتاج عرضاً مختلفاً لكل صورة، وهو ما لا يفعله
            # GridView: عمود قابل للتمرير، وارتفاع كل صف يُحسب من صوره.
            self.grid = ft.Column(
                expand=True,
                spacing=JUSTIFIED_GAP,
                scroll=ft.ScrollMode.AUTO,
                on_scroll=self._on_grid_scroll,
                scroll_interval=120,
            )
        else:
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
        # سطر واحد بعلامة قصّ: العدّ في صندوق يتمدد، فلا يدفع الصفّ أوسع من
        # عموده ويرسم فوق الشريط الجانبي (قيس عند 920: آخر رقم من العدّ كان
        # يُرسم داخل لوحة الشريط).
        self.count_text = ft.Text(
            "", size=13, color=MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS
        )
        self.list_area = ft.Column(expand=True, spacing=0)

        summary = self.library.summary_counts()
        # قبل بناء التحذيرات: تحذير الفشل يقرأ هذه الخريطة، وإلا ظهر متأخراً
        # برسمة واحدة عند فتح مكتبة فيها صور تعذّرت.
        self._thumb_failures = self.library.thumb_failure_map()
        # آخر عدد معروف لـ«بلا مصغرة»، وحالة الحساب الجاري. الرسم يقرأ الأول
        # ولا يحسب: الحساب على خيط (انظر _start_missing_thumbs_count).
        if not hasattr(self, "_missing_count"):
            self._missing_count: int | None = None
            self._missing_busy = False
            # النسخة التي حُسب عندها العدد: بلا هذا يبقى الرقم قديماً بعد عمل
            # خلفي يصنع مصغرات، فتقول الشريحة «بلا مصغرة» عن صور لها مصغرة.
            self._missing_count_version = -1
        # أحداث الجلسة (ترقية، سجل حذف، خطأ إقلاع): تُنسخ مرة إلى الشاشة،
        # ولا تُمحى بإعادة بناء. أما ما يصف حالة فيُقرأ من المكتبة كل بناء.
        # القائمة تعيش الجلسة، وهذه الشاشة تُبنى من جديد عند كل عودة من
        # التفاصيل: بلا هذا الشرط كانت العودة تمحو كل حدث جرى قبلها.
        if not hasattr(self, "_event_notices"):
            self._event_notices: list[EventNotice] = []
            self._events_expanded = False
        self._absorb_notices()
        self._alerts_area = ft.Column(
            self._build_alerts(summary), spacing=8, scroll=ft.ScrollMode.AUTO
        )
        self._alerts_area.visible = bool(self._alerts_area.controls)
        self._alerts_host = ft.Container(
            content=self._alerts_area,
            height=self._alerts_strip_height(self._alerts_area.controls),
            visible=self._alerts_area.visible,
        )
        # الشريط يُبنى مرة ويُستبدل محتواه عند الطي أو الإخفاء: إعادة بناء الصفحة
        # كاملة لكل سهم تُعيد رسم الشبكة وتفقد موضع التمرير.
        self.sidebar_host = ft.Container(content=self._build_sidebar(summary))
        # ربط حدث تغيير الحجم: لو رفضته النسخة (صفحة بلا حدث) فالشبكة تُرسم
        # كما هي، وفقدان إعادة الترتيب عند التغيير لا يُسقط الشاشة.
        with contextlib.suppress(Exception):
            self.page.on_resize = self._on_page_resize
        # الترويسة في حاوية مستقلة: تغيير الحجم يعيد بناءها وحدها، بلا
        # إعادة بناء الشاشة كلها فيفقد التمرير موضعه.
        self.header_host = ft.Container(content=self._build_header())
        # صفّ العدّ والمفاتيح في حاوية مستقلة: عند الضيق يصير سطرين، وإعادة
        # بناء الشاشة كلها لتغيير سطر تفقد التمرير موضعه.
        self.filter_host = ft.Container(content=self._build_filter_area())
        self.root.content = self._page_shell(
            self.header_host,
            self._alerts_host,
            ft.Row(
                [
                    self.sidebar_host,
                    ft.Column(
                        [
                            ft.Row([self.search_field]),
                            self.filter_host,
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
        self._refresh_list(update=False, keep_position=restore)
        self.page.update()
        if restore:
            self._restore_scroll()

    def _data_folder_present(self) -> bool:
        """هل مجلد Data موجود الآن؟ سؤال يُسأل عند الرسم لا عند الإقلاع."""
        return self.library.data_dir.is_dir()

    @staticmethod
    def _thumb_failure_message(failures: dict[str, str], reason: str | None) -> str:
        """نصّ تحذير فشل المصغرات: يقول فعل البرنامج، لا حال القرص.

        كان ينتهي بـ«الصور نفسها سليمة في مكانها ولم تُحذف»، وهو ادّعاء عن
        القرص لا يُقاس في شريط تحذير: الصورة قد تكون ذهبت من خارج البرنامج.
        والمعلوم هنا فعلُ البرنامج: المصغرة فشلت، ولم يحذف صورة — ويُقال ذلك.
        """
        if reason is None:
            head = (
                f"تعذّر تجهيز المصغرات: {photo_count(len(failures))}."
                " السبب غير معروف، وتفاصيله في تلميح البطاقة."
            )
        else:
            head = f"تعذّر تجهيز المصغرات: {photo_count(len(failures))}. أول سبب: {reason}."
        return head + " ولم يحذف البرنامج صورة منها."

    def _alerts_strip_height(self, alerts: list[ft.Control]) -> int | None:
        """ارتفاع شريط التحذيرات: بلا حدّ حتى ثلث النافذة، ثم يثبت ويُمرَّر.

        الشريط لا ينمو بعد السقف: الشاشة التي تأخذ نصفها تحذيرات لا تترك
        صورها. وما زاد يُقرأ بالتمرير داخل الشريط، فلا يُخفى شيء ولا يُدفن
        خبر مهم تحت أخبار عادية.

        والارتفاع يُقدَّر من عدد الأسطر لا من قياسها: القياس يحتاج رسماً،
        والقاعدة هنا «لا ينمو» لا «يبلغ هذا الحدّ بالضبط».
        """
        if not alerts:
            return None
        page_height = getattr(self.page, "height", None) or 0
        cap = int(page_height / ALERTS_STRIP_SHARE) if page_height else ALERTS_STRIP_FALLBACK
        cap = max(cap, ALERTS_STRIP_MIN)
        needed = sum(
            ALERT_WITH_DETAIL_HEIGHT
            if isinstance(getattr(alert, "content", None), ft.Column)
            else ALERT_ROW_HEIGHT
            for alert in alerts
        ) + 8 * (len(alerts) - 1)
        return cap if needed > cap else None

    def _build_alerts(self, summary: dict[str, int] | None = None) -> list[ft.Control]:
        """تحذيرات البيانات، مرتّبة بالأشدّ لا بالأحدث.

        الترتيب يُقال في المستند: ما يمسّ ملفاته أو يمنع عملاً أولاً (مجلد
        البيانات، ملفات مفقودة، فحص تعذّر، وما جرى لملفاته)، ثم ما يمسّ عرضاً
        (المصغرات، حساب الألوان). والأحداث تُرتَّب بوقوعها بينها، لا تُرفع
        فوق الأشدّ لأنها أحدث.
        """
        placed: list[tuple[int, int, ft.Control]] = []

        def add(rank: int, control: ft.Control) -> None:
            placed.append((rank, len(placed), control))

        if summary is None:
            summary = self.library.summary_counts()
        # فهرس لا يُكتب عليه: المكتبة تُعرض ولا تُغيَّر. التحذير ثابت ما دامت
        # الحالة قائمة (لا حدث عابر)، ومعه المخرج: فهرس جديد فوق الصور نفسها.
        if getattr(self.library, "read_only", False):
            add(
                0,
                self._alert(
                    "فهرس المكتبة لا يمكن الكتابة عليه: المكتبة مفتوحة للعرض "
                    "لا للتغيير، فلا يُحفظ قصّ ولا تاريخ ولا تصنيف ولا حذف. "
                    "الصور نفسها لم تُمسّ، ويمكن بناء فهرس جديد فوقها.",
                    bgcolor="#FEF2F2",
                    color="#991B1B",
                    icon=ft.Icons.LOCK_OUTLINE,
                    action=ft.Row(
                        [
                            ft.TextButton(
                                "ابنِ فهرساً جديداً",
                                icon=ft.Icons.AUTORENEW,
                                on_click=lambda _event: self._rebuild_index_here(),
                                style=ft.ButtonStyle(color="#991B1B"),
                            ),
                            # الطريق الثاني كان جملة تقول «انسخ مجلد المكتبة
                            # بنفسك»: نُفِّذ زرّاً، وتقريره أرقام من القرص.
                            ft.TextButton(
                                "انسخ المكتبة إلى مجلد",
                                icon=ft.Icons.COPY_ALL_OUTLINED,
                                on_click=self._copy_library_to_folder,
                                style=ft.ButtonStyle(color="#991B1B"),
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                ),
            )
        # يُقاس الآن لا عند الإقلاع: مجلد أُعيد بعد أن غاب (قرص وُصل، أو مجلد
        # أُنشئ) يبقى التحذير عنه حتى يُفحص، وهو ادّعاء عن القرص لا يُقاس.
        if not self._data_folder_present():
            add(
                0,
                self._alert(
                    # المسار يُعزل: نص لاتيني داخل جملة عربية يزحزح كلماتها
                    "مجلد البيانات غير موجود أو غير قابل للقراءة: "
                    f"{isolate_ltr(str(self.library.data_dir))}"
                    " — لم يُحذف أي شيء من الفهرس.",
                    bgcolor="#FEF2F2",
                    color="#991B1B",
                    icon=ft.Icons.FOLDER_OFF_OUTLINED,
                    action=ft.TextButton(
                        "إنشاء أو اختيار مجلد",
                        icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED,
                        on_click=lambda _event: self.open_library_dialog(),
                        style=ft.ButtonStyle(color="#991B1B"),
                    ),
                ),
            )
        else:
            missing = summary["missing"]
            if missing:
                add(
                    1,
                    self._alert(
                        # «مفقودة» ادّعاء عن القرص، وهو من الفهرس: يُقال معه
                        # متى فُحص القرص، وإلا قرأ صاحبه خبراً بلا تاريخ.
                        f"ملفاتها مفقودة من Data: {photo_count(missing)}، "
                        "واسمها وتاريخها وقصّها محفوظة."
                        f" {self._scan_basis_text()}"
                        " إن كان المجلد قد عاد فحدّث المكتبة ليُقرأ من جديد.",
                        bgcolor="#FFFBEB",
                        color="#92400E",
                        icon=ft.Icons.FILE_PRESENT_OUTLINED,
                        action=ft.TextButton(
                            "تحديث الآن",
                            icon=ft.Icons.REFRESH,
                            on_click=lambda _event: self._on_refresh(None),
                            style=ft.ButtonStyle(color="#92400E"),
                        ),
                    ),
                )
        # قد يُبنى الشريط قبل بناء الشاشة (نداء مباشر في اختبار أو تحديث مبكر):
        # الحالة تُهيَّأ هنا كما تُهيَّأ هناك، فلا يقرأ الشريط عموداً غير موجود.
        if not hasattr(self, "_missing_count"):
            self._missing_count = None
            self._missing_busy = False
            self._missing_count_version = -1
        # عمل خلفي (مصغرات تُبنى) يكتب في الفهرس: العدد المخزَّن صار قديماً في
        # اللحظة التي يُقرأ فيها، وهي اللحظة الوحيدة التي تهمّ. فالشريط يطلب
        # الحساب من نفسه بدل أن ينتظر إعادة رسم الشبكة — وهي قد لا تقع بعد
        # انتهاء العامل إطلاقاً، فيبقى «بلا مصغرة: 40» على مكتبة مكتملة.
        if hasattr(self, "page") and self._missing_count_version != self.library.write_version:
            self._start_missing_thumbs_count()
        # عدد واحد لادّعاء واحد: الشريحة والشعار يتحدثان عن الشيء نفسه على
        # الشاشة نفسها. وكان الشعار يعدّ من الفهرس («لها مصغرة» في العمود)
        # والشريحة تعدّ من القرص (ملف المصغرة موجود؟). فمصغرة حُذفت من الكاش
        # من خارج التطبيق يعطي رقمين في لحظة واحدة: قيس 3 في الشريحة و2 في
        # الشعار. والقرص هو الصادق: من لا ملف مصغرة له لا مصغرة له.
        pending_thumbs = (
            self._missing_count
            if getattr(self, "_missing_count", None) is not None
            else summary["pending"]
        )
        # والعدد الصادق إن لم يكن محسوباً بعد: يُقال عدد الفهرس، ويُطلب الحساب
        # من مواضعه (بناء الشاشة، تغيّر نسخة الكتابة، فتح الشريحة) لا من هنا:
        # الشريط قد يُبنى قبل أن تكون للشاشة صفحة.
        if pending_thumbs and summary["ok"]:
            # «جاري التجهيز» ادّعاء عن العامل لا عن الصور: عدد الصور بلا مصغرة
            # يبقى صادقاً وهو متوقف، أما «جاري» فلا. فتقول الجملة الحالتين.
            running = bool(getattr(getattr(self, "thumbs", None), "running", False))
            if running:
                said = f"جاري تجهيز المصغرات: {photo_verb('بقي')} {photo_count(pending_thumbs)}."
                action = None
            else:
                # تحذير حالة بلا زر: كان يقول الطريق بكلمات («من الإعدادات ←
                # سلامة المكتبة») ولا يفعل شيئاً، وهو التحذير الوحيد في الشريط
                # بلا مخرج يعمل. والزر هنا يفعل ما يقوله، من الشاشة التي رأى
                # فيها النقص.
                said = f"بلا مصغرة: {photo_count(pending_thumbs)}، والتجهيز متوقف."
                # اسم واحد لفعل واحد: الزرّ في الشريط وفي المنطقة الفارغة
                # يقول الشيء نفسه، والصفحة تسمّيه به (قرار 65).
                action = ft.TextButton(
                    "أعد صناعة المصغرات",
                    icon=ft.Icons.REFRESH,
                    on_click=self._retry_missing_thumbs,
                    style=ft.ButtonStyle(color="#334155"),
                )
            add(
                4,
                self._alert(
                    said,
                    bgcolor="#F1F5F9",
                    color="#334155",
                    icon=ft.Icons.AUTO_AWESOME_OUTLINED,
                    action=action,
                ),
            )
        failures = getattr(self, "_thumb_failures", {})
        if failures:
            first_path, raw_error = next(iter(failures.items()))
            message = self._thumb_failure_message(failures, reason_text(raw_error))
            add(
                3,
                self._alert(
                    # ما يُعرف هنا فعلُ البرنامج، لا حال القرص: المصغرة فشلت،
                    # وأما «الصورة سليمة في مكانها» فادّعاء عن القرص لا يُقاس
                    # في شريط تحذير (وللمكتبة كلها فحصٌ يقول ذلك). والذي جرى
                    # فعلاً أن البرنامج لم يحذف شيئاً — وهذا ما تقوله
                    # ``_thumb_failure_message`` في آخر جملتها، فتُستعمل كما هي:
                    # كان المنادي يضيف الجملة بعدها فتُقرأ مرتين (قرار 74).
                    message,
                    bgcolor="#FEF2F2",
                    color="#991B1B",
                    icon=ft.Icons.BROKEN_IMAGE_OUTLINED,
                    detail=str(self.library.data_dir / first_path),
                    action=ft.TextButton(
                        "إعادة المحاولة",
                        icon=ft.Icons.REFRESH,
                        on_click=lambda _event: self._retry_failed_thumbs(),
                        style=ft.ButtonStyle(color="#991B1B"),
                    ),
                ),
            )
        trouble = getattr(self.library.last_scan, "trouble", None)
        if trouble:
            add(
                2,
                self._alert(
                    trouble,
                    bgcolor="#FFFBEB",
                    color="#92400E",
                    icon=ft.Icons.WARNING_AMBER_OUTLINED,
                    action=ft.TextButton(
                        "إعادة الفحص",
                        icon=ft.Icons.REFRESH,
                        on_click=lambda _event: self._on_refresh(None),
                        style=ft.ButtonStyle(color="#92400E"),
                    ),
                ),
            )
        self._absorb_notices()
        if self._events_expanded:
            shown = list(self._event_notices)
        else:
            shown = self._event_notices[-EVENT_ALERTS_SHOWN:]
        hidden = len(self._event_notices) - len(shown)
        if hidden > 0:
            add(
                2,
                self._alert(
                    f"{event_count(hidden)} أخرى في هذه الجلسة لم تُعرض.",
                    bgcolor="#EFF6FF",
                    color="#1E3A8A",
                    icon=ft.Icons.MORE_HORIZ,
                    action=ft.TextButton(
                        "عرضها",
                        icon=ft.Icons.UNFOLD_MORE,
                        on_click=lambda _event: self._expand_events(),
                        style=ft.ButtonStyle(color="#1E3A8A"),
                    ),
                ),
            )
        for notice in shown:
            bgcolor, color = ("#FEF2F2", "#991B1B") if notice.danger else ("#EFF6FF", "#1E3A8A")
            icon = ft.Icons.STORAGE_OUTLINED if notice.danger else ft.Icons.INFO_OUTLINE
            add(
                2,
                self._alert(
                    notice.text,
                    bgcolor=bgcolor,
                    color=color,
                    icon=icon,
                    action=ft.TextButton(
                        "إخفاء",
                        icon=ft.Icons.CLOSE,
                        on_click=lambda _event, text=notice.text: self._dismiss_notice(text),
                        style=ft.ButtonStyle(color=color),
                    ),
                ),
            )
        # الجاري آخر القائمة لا أولها: سطر يزول وحده لا يزحزح تقريراً يحتاج
        # قراراً. قيس في إطار من الشاشة: التقرير التالف كان تحت سطر الحساب.
        # الأحداث تبقى بترتيب وقوعها؛ المرتّب هنا هو موضع الجاري وحده.
        progress = getattr(self.library, "colour_backfill", None)
        if progress:
            # خمس إلى إثنتي عشرة دقيقة من القراءة بلا كلمة هي نفس عيب شريط
            # التحذيرات: التطبيق يعرف أنه يعمل ولا يقول.
            done, total = progress
            # الباقي لا المنجز: عند الصفر يصير «لا صور من صورتين» كلاماً مكسوراً
            add(
                5,
                self._alert(
                    f"جاري حساب بصمة الألوان: {photo_verb('بقي')} "
                    f"{photo_count(max(total - done, 1), accusative=True)}"
                    f" من {photo_count(total, accusative=True)}. "
                    "التشابه اللوني يظهر بعدها.",
                    bgcolor="#F1F5F9",
                    color="#334155",
                    icon=ft.Icons.PALETTE_OUTLINED,
                ),
            )
        return [control for _, _, control in sorted(placed, key=lambda item: (item[0], item[1]))]

    def _absorb_notices(self) -> None:
        """ينقل أحداث المكتبة إلى قائمة الشاشة مرة واحدة.

        ما يصف حالة - نقص ملفات، مصغرات معلّقة أو فاشلة، فهرس تالف، مشكلة
        فحص - لا يمر من هنا: يُقرأ من المكتبة عند كل بناء، فلا تمحوه إعادة
        رسم ولا يضيع إن سبق البناء الأول.
        """
        while self.library.notices:
            notice = self.library.notices.pop(0)
            # جملة «للقراءة فقط» لها موضعها الثابت في شريط التحذير، ومعها
            # مخرجاها. وكانت تُعرض مرتين: الشريط، ثم بطاقة حدث تحته بالجملة
            # نفسها (قيس 01:31 في نافذة 920). فتُسقط هنا، لا تُقال مرتين.
            if self.library.read_only and notice == READ_ONLY_NOTICE:
                continue
            if all(event.text != notice for event in self._event_notices):
                self._event_notices.append(EventNotice(notice))
        corrupt = self.library.corrupt_index_notice
        if corrupt:
            # تقرير الفهرس التالف حدث جلسة لا حالة: بعد نقله وبناء فهرس جديد
            # لم يعد الشرط قائماً، وما بقي أنه وقع. يُنقل مرة واحدة، فيبقى بعد
            # إعادة البناء، ويُخفى بقرار المستخدم - ويعود في التشغيل القادم إن
            # تكرر التلف، لأن كل فتح يقرأ حالته من جديد.
            self.library.corrupt_index_notice = None
            if all(event.text != corrupt for event in self._event_notices):
                self._event_notices.append(EventNotice(corrupt, danger=True))
        if len(self._event_notices) > EVENT_ALERTS_KEPT:
            del self._event_notices[: len(self._event_notices) - EVENT_ALERTS_KEPT]

    def _expand_events(self) -> None:
        """يعرض ما تجاوز السقف: الطي يحفظ مكان التنبيه المهم، لا يخفيه."""
        self._events_expanded = True
        self._refresh_alerts()

    def _dismiss_notice(self, notice: str) -> None:
        """الإخفاء قرار المستخدم: لا تُزال الرسالة إلا بضغطه."""
        self._event_notices = [event for event in self._event_notices if event.text != notice]
        self._refresh_alerts()

    @staticmethod
    def _alert(
        message: str,
        *,
        bgcolor: str,
        color: str,
        icon: ft.IconData,
        action: ft.Control | None = None,
        detail: str | None = None,
    ) -> ft.Control:
        row: list[ft.Control] = [
            ft.Icon(icon, size=18, color=color),
            ft.Text(message, size=12, color=color, expand=True),
        ]
        if action is not None:
            row.append(action)
        content: ft.Control = ft.Row(
            row,
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        if detail is not None:
            # المسار سطر مستقل باتجاه LTR. داخل جملة عربية يعيد ترتيب الكلمات
            # حوله، فلا تبقى الجملة ولا المسار مقروءين.
            content = ft.Column(
                [
                    content,
                    ft.Container(
                        alignment=ft.Alignment.CENTER_LEFT,
                        content=ft.Text(
                            ltr(elide_middle(detail)),
                            size=11,
                            color=color,
                            text_align=ft.TextAlign.LEFT,
                            no_wrap=True,
                            overflow=ft.TextOverflow.CLIP,
                            tooltip=detail,
                        ),
                    ),
                ],
                spacing=4,
                tight=True,
            )
        return ft.Container(
            bgcolor=bgcolor,
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            content=content,
        )

    def _header_narrow(self) -> bool:
        """هل النافذة أضيق من أن تحمل العنوان وأسماء الأزرار الثانوية معاً؟

        قيس في نافذة 920x640، وهي الحد الأدنى المعلن في ui/base.py: الأزرار
        الخمسة أخذت 736 من 832 بكسل، فنال العنوان 96 من 270 يحتاجها، فرُسم
        خارج حاوية الترويسة وقُطع عند حافة النافذة: "مور" بدل "مكتبة الصور".
        """
        width = getattr(self.page, "width", None) or 1200
        return width < HEADER_NARROW_WIDTH

    def _build_filter_area(self) -> ft.Control:
        """العدّ والمفاتيح: سطر واحد في العرض الواسع، وسطران عند الضيق.

        قيس عند 920: سطر واحد بالمفاتيح الثلاثة يترك للعدّ 45 بكسل، فيُقصّ
        إلى «8 …» — عدّ لا يُقرأ. وسطر واحد بفاصل متمدد يفيض عن العمود فيُرسم
        فوق الشريط الجانبي. السطران يحلّان الأمرين: العدّ يأخذ عرضه، والمفاتيح
        تحته.
        """
        count = ft.Container(content=self.count_text)
        self._no_thumb_chip = ft.Switch(
            label=self._no_thumb_label(),
            value=self.no_thumb_only,
            active_color=PRIMARY,
            on_change=self._on_toggle_no_thumb,
        )
        switches = [
            self._no_thumb_chip,
            ft.Switch(
                label=self._guessed_date_label(),
                value=self.guessed_date_only,
                active_color=PRIMARY,
                on_change=self._on_toggle_guessed_date,
                tooltip=self._date_disagreement_note(),
            ),
            self._thumb_fit_control(),
            ft.Switch(
                label="إخفاء المكرر",
                value=self.hide_duplicates,
                active_color=PRIMARY,
                on_change=self._on_toggle_duplicates,
            ),
        ]
        if self._header_narrow():
            return ft.Column(
                [
                    ft.Row([count]),
                    ft.Row(switches, wrap=True, spacing=8, run_spacing=4),
                ],
                spacing=6,
                tight=True,
            )
        return ft.Row(
            [count, ft.Container(expand=True), *switches],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_header(self) -> ft.Control:
        narrow = self._header_narrow()
        self._header_narrow_state = narrow
        # العنوان محبوس في صندوقه: بلا ذلك يُرسم خارج الترويسة عند الضيق،
        # والقصّ بعلامة أصدق من نصّ يخرج عن إطاره بلا علامة.
        title = ft.Column(
            [
                ft.Text(
                    "مكتبة الصور",
                    size=26,
                    weight=ft.FontWeight.BOLD,
                    color="#FFFFFF",
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Text(
                    "نظّم صورك في تصنيفات وابحث عنها بسرعة",
                    size=13,
                    color="#CBD5E1",
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
            spacing=2,
            tight=True,
            expand=True,
        )
        # النوع المشترك: الفرعان يعطيان زرّين مختلفين لنفس الموضع
        capture: ft.Control
        colours: ft.Control
        select: ft.Control
        if narrow:
            # الاسم ينتقل إلى التلميح: الإجراء يبقى معروفاً، والمزاحمة تنتهي.
            capture = ft.IconButton(
                ft.Icons.SCREENSHOT_MONITOR,
                tooltip="التقاط: ابحث عن صورة تراها على الشاشة",
                icon_color="#FFFFFF",
                on_click=self._on_capture,
            )
            colours = ft.IconButton(
                ft.Icons.PALETTE,
                tooltip="مقارنة الألوان: قارن لونين أو أكثر بأرقام",
                icon_color="#FFFFFF",
                on_click=self._on_colour_tool,
            )
            select = ft.IconButton(
                ft.Icons.CHECKLIST,
                tooltip="تحديد: اختر عدة صور لتدويرها أو تصديرها أو حذفها",
                icon_color="#FFFFFF",
                on_click=self._on_toggle_select_mode,
            )
        else:
            capture = ft.TextButton(
                "التقاط",
                icon=ft.Icons.SCREENSHOT_MONITOR,
                tooltip="ابحث عن صورة تراها على الشاشة",
                on_click=self._on_capture,
                style=ft.ButtonStyle(color="#FFFFFF"),
            )
            colours = ft.TextButton(
                "مقارنة الألوان",
                icon=ft.Icons.PALETTE,
                tooltip="قارن لونين أو أكثر بأرقام",
                on_click=self._on_colour_tool,
                style=ft.ButtonStyle(color="#FFFFFF"),
            )
            select = ft.TextButton(
                "تحديد",
                icon=ft.Icons.CHECKLIST,
                on_click=self._on_toggle_select_mode,
                style=ft.ButtonStyle(color="#FFFFFF"),
            )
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
                    title,
                    capture,
                    colours,
                    select,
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

    # عمر الفحص الذي يُعدّ شاهداً على الرقم. يوم واحد: فحص من اليوم يشهد،
    # وأقدم منه يعني أن القرص قد يكون تغيّر تحت الفهرس بلا أن يعلم أحد.
    SCAN_WITNESS_HOURS = 24
    # علامة الرقم الذي لا شاهد له.
    UNWITNESSED_MARK = "؟"

    def _library_count_mark(self) -> str | None:
        """علامة على بطاقة «الكل» حين لا يوجد فحص حديث يشهد لرقمها."""
        scanned = self.library.last_scan_at()
        if scanned is None:
            return self.UNWITNESSED_MARK
        age = datetime.now() - scanned
        if age > timedelta(hours=self.SCAN_WITNESS_HOURS):
            return self.UNWITNESSED_MARK
        return None

    def _scan_basis_text(self) -> str:
        """على أي شيء يستند كل ما يقوله الفهرس عن القرص: وقت آخر فحص.

        واحدة لموضعين: تلميح بطاقة «الكل»، وتحذير الصور المعروفة الغياب.
        ونصّان يفترقان في وقت واحد يصيران نصوصاً تكذب أحدهما.
        """
        scanned = self.library.last_scan_at()
        if scanned is None:
            return "القرص لم يُفحص بعد، فما يُقال عنه من الفهرس وحده."
        return f"آخر فحص للقرص: {format_date_ltr(scanned)}."

    def _library_count_tooltip(self, summary: dict[str, int]) -> str:
        """على أي شيء يستند رقم «الكل»: الفهرس، وآخر فحص للقرص.

        الرقم يُقرأ من صفوف الفهرس لا من القرص، وصورة حُذفت من خارج البرنامج
        تبقى معدودة حتى يُفحص. فيُقال مصدره ووقته، بدل رقم يُقرأ «هذا ما في
        مكتبتي» وهو ما في فهرسي آخر مرة فُحص.
        """
        lines = [f"في الفهرس: {photo_count(summary['ok'])}.", self._scan_basis_text()]
        if summary["missing"]:
            lines.append(f"ومنها معروفة الغياب: {photo_count(summary['missing'])}.")
        return "\n".join(lines)

    @staticmethod
    def _dupe_count_text(state) -> str:
        """رقم الشريط: المكرر كما أُعلن، ومنه ما لم يبق كذلك.

        «3» وحدها كانت تقول «ثلاث مجموعات مكررة» عن مجموعتين تغيّر عضو فيهما.
        فإذا لم يبقَ كلها كما أُعلن صار الرقم «2 من 3»: الأول ما يزال مكرراً،
        والثاني ما أُعلن.
        """
        if state.changed or state.broken:
            return f"{len(state.intact)} من {state.total}"
        return str(len(state.intact))

    @staticmethod
    def _dupe_tooltip(state) -> str:
        """ثلاث حالات، ثلاث جمل: مكررة، لم تعد متطابقة، وفيها عضو بلا ملف."""
        lines = [f"مكررة كما أُعلنت: {group_count(len(state.intact))}"]
        if state.changed:
            lines.append(f"لم تعد متطابقة: {group_count(len(state.changed))}")
        if state.broken:
            lines.append(f"فيها عضو بلا ملف: {group_count(len(state.broken))}")
        lines.append("القياس بالحجم والطابع، والبصمة الكاملة عند النقل.")
        return "\n".join(lines)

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
        # «مجموعة مكررة» ادّعاء عن الملفات: تُقاس بالرخيص (وجود وحجم وطابع) ولا
        # يُقرأ بايت. والمجموعة التي تغيّر عضو فيها ليست مكررة، وتُقال بجملتها.
        dupe_state = self.library.duplicate_groups_state()
        duplicates = len(dupe_state.intact)
        trashed = self.library.count("trashed")
        signature = (
            tuple(categories),
            self.active_category,
            self._categories_section_open(),
            tuple(sorted(self._collapsed_categories())),
        )
        cache = getattr(self, "_sidebar_cache", None)
        if cache is not None and cache[0] == signature:
            cached = cache[2]
            all_text = cached.get("all")
            if all_text is not None:
                all_text.value = str(summary["ok"])
            for category in categories:
                # القسم المطوي أو العقدة المطوية لا بطاقة لها في هذا الرسم
                text = cached.get(category)
                if text is not None:
                    text.value = str(counts.get(category, 0))
            for key, value in (("trash", trashed), ("dupes", duplicates)):
                text = cached.get(key)
                if text is None:
                    continue
                if key == "dupes":
                    text.value = self._dupe_count_text(dupe_state)
                    text.tooltip = self._dupe_tooltip(dupe_state)
                else:
                    text.value = str(value)
            return cache[1]

        if not self._categories_section_open():
            # الإخفاء الحقيقي: الشريط يصير شريطاً رفيعاً بزر واحد، والشبكة تأخذ
            # العرض كله. إخفاء البطاقات وحده كان يترك 270 بكسل فارغة على الشاشة.
            strip = ft.Container(
                width=52,
                bgcolor=CARD,
                border_radius=16,
                border=ft.Border.all(1, BORDER),
                padding=ft.Padding.symmetric(vertical=10, horizontal=6),
                content=ft.Column(
                    [
                        ft.IconButton(
                            ft.Icons.CHEVRON_LEFT,
                            tooltip="إظهار التصنيفات",
                            icon_size=18,
                            on_click=self._toggle_categories_section,
                        ),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            )
            self._sidebar_cache = (signature, strip, dict[str, ft.Text]())
            return strip
        texts: dict[str, ft.Text] = {}
        all_tile = self._category_tile(
            None,
            "الكل",
            summary["ok"],
            ft.Icons.PHOTO_LIBRARY_OUTLINED,
            tooltip=self._library_count_tooltip(summary),
            mark=self._library_count_mark(),
        )
        texts["all"] = self._count_text_of(all_tile)
        tiles: list[ft.Control] = [all_tile]
        if self._categories_section_open():
            for node, depth in self._visible_nodes(self.library.category_tree()):
                tile = self._category_tile(
                    node.path,
                    node.path.rsplit("/", 1)[-1] or "بدون تصنيف",
                    counts.get(node.path, 0),
                    ft.Icons.FOLDER_OUTLINED,
                    depth=depth,
                    has_children=bool(node.children),
                    expanded=node.path not in self._collapsed_categories(),
                )
                texts[node.path] = self._count_text_of(tile)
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
                            ft.IconButton(
                                ft.Icons.EXPAND_MORE
                                if self._categories_section_open()
                                else ft.Icons.CHEVRON_LEFT,
                                tooltip="طي التصنيفات"
                                if self._categories_section_open()
                                else "إظهار التصنيفات",
                                icon_size=18,
                                on_click=self._toggle_categories_section,
                            ),
                            ft.Container(
                                expand=True,
                                on_click=self._toggle_categories_section,
                                content=ft.Row(
                                    [
                                        ft.Icon(
                                            ft.Icons.CATEGORY_OUTLINED,
                                            size=18,
                                            color=PRIMARY,
                                        ),
                                        ft.Text(
                                            "التصنيفات",
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=TEXT,
                                        ),
                                    ],
                                    spacing=6,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                ),
                            ),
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
                    ft.KeyboardListener(
                        expand=True,
                        on_key_down=self._on_key_down,
                        content=ft.ListView(expand=True, controls=tiles, spacing=2),
                    ),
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
                                    "dupes",
                                    ft.Text(
                                        self._dupe_count_text(dupe_state),
                                        size=11,
                                        color=MUTED,
                                        tooltip=self._dupe_tooltip(dupe_state),
                                    ),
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
                # نافذة قصيرة كانت تقصّ آخر صفّين (التكرارات والسلة) بلا
                # وسيلة للوصول إليهما: القائمة تتمدد والصفوف الثابتة تُدفع
                # خارج الإطار. بالتمرير يبقى كل شيء قابلاً للوصول، ويُرى
                # القصّ في الرسم عند 150% بصفّ «السلة» نصفه تحت شريط الحالة.
                scroll=ft.ScrollMode.AUTO,
            ),
        )
        self._sidebar_cache = (signature, sidebar, texts)
        return sidebar

    # مفتاح إعدادات قسم التصنيفات: يُحفظ مع مجلد المكتبة في ملف واحد
    CATEGORIES_SECTION_KEY = "categories_section_open"
    # مفتاح وضع عرض المصغرة، يُحفظ مع إعدادات المستخدم خارج المكتبة.
    THUMB_FIT_KEY = "thumbnail_fit"

    def _categories_section_open(self) -> bool:
        """هل قسم التصنيفات مفتوح؟ يُحفظ مع إعدادات المستخدم خارج المكتبة."""
        if not hasattr(self, "_categories_open_state"):
            stored = load_setting(self.CATEGORIES_SECTION_KEY, True)
            self._categories_open_state = stored if isinstance(stored, bool) else True
        return self._categories_open_state

    def _toggle_categories_section(self, _event=None) -> None:
        """يُخفي القسم كله أو يُظهره، ويُحفظ الاختيار فلا يعود مع كل إقلاع."""
        value = not self._categories_section_open()
        self._categories_open_state = value
        # حفظ طيّ القسم تحسين: لو تعذّر (قرص أو صلاحية) بقي الطيّ صحيحاً في
        # هذه الجلسة، وفشل حفظ تفضيل لا يستحق رسالة على الشاشة.
        with contextlib.suppress(OSError):
            save_setting(self.CATEGORIES_SECTION_KEY, value)
        self._refresh_sidebar()

    def _thumb_fit(self) -> str:
        """كيف تُعرض المصغرة: مقصوصة، أو صفوفاً مبرَّرة، أو كاملة بخلفية مموّهة."""
        if not hasattr(self, "_thumb_fit_value"):
            # الافتراضي «كامل»: الصورة كلها بخلفية مموّهة. اختاره المستخدم
            # بنفسه، فلا يُعاد إلى المقصوص بلا طلب منه.
            stored = load_setting(self.THUMB_FIT_KEY, THUMB_FIT_BLUR)
            self._thumb_fit_value = stored if stored in THUMB_FITS else THUMB_FIT_BLUR
        return self._thumb_fit_value

    def _sync_fit_wanted(self) -> None:
        """يخبر عامل المصغرات إن كان الوضع الحالي يحتاج المصغرة الكاملة."""
        # إبلاغ عامل المصغرات بالوضع: قد يكون غائباً (شاشة بلا عامل)، والوضع
        # يُبلَّغ في النداء التالي، فلا شيء يضيع.
        with contextlib.suppress(Exception):
            self.thumbs.fit_wanted = self._thumb_fit() != THUMB_FIT_COVER

    def _set_thumb_fit(self, value: str) -> None:
        """يبدّل وضع العرض ويحفظه، ثم يعيد بناء الشاشة بالوضع الجديد."""
        if value not in THUMB_FITS or value == self._thumb_fit():
            return
        self._thumb_fit_value = value
        # كما في طيّ التصنيفات: التبديل وقع على الشاشة، وحفظ تفضيله لا يجوز
        # أن يُفشل التبديل نفسه.
        with contextlib.suppress(OSError):
            save_setting(self.THUMB_FIT_KEY, value)
        self.show_library(restore=False)

    def _thumb_fit_control(self) -> ft.Control:
        """ثلاثة أوضاع في زر واحد: التسمية تقول الشكل لا المصطلح."""
        return ft.SegmentedButton(
            selected=[self._thumb_fit()],
            allow_empty_selection=False,
            allow_multiple_selection=False,
            show_selected_icon=False,
            segments=[
                ft.Segment(value=THUMB_FIT_COVER, label="مقصوص"),
                ft.Segment(value=THUMB_FIT_JUSTIFIED, label="صفوف"),
                ft.Segment(value=THUMB_FIT_BLUR, label="كامل"),
            ],
            on_change=self._on_thumb_fit_change,
        )

    def _on_thumb_fit_change(self, event) -> None:
        # flet لا يضع الاختيار في event.selected لهذا الزر: يرسله في data
        # ويطبّقه على الزر قبل وصول الحدث. قراءة selected وحدها جعلت الزر
        # لا يفعل شيئاً على الشاشة، فالمصدر الآن الزر ثم data ثم selected.
        # والقائمة الفارغة تعني الوضع الأول لا لا شيء.
        raw = getattr(getattr(event, "control", None), "selected", None)
        if not raw:
            raw = getattr(event, "data", None)
        if not raw:
            raw = getattr(event, "selected", None)
        selected = [raw] if isinstance(raw, str) else list(raw or [])
        chosen = next(iter(selected), THUMB_FIT_BLUR)
        self._set_thumb_fit(chosen if chosen in THUMB_FITS else THUMB_FIT_BLUR)

    def _collapsed_categories(self) -> set[str]:
        """العقد المطوية: فارغة تعني كل شيء مفتوح، فلا يختفي تصنيف بلا سبب."""
        if not hasattr(self, "_collapsed_nodes"):
            self._collapsed_nodes: set[str] = set()
        return self._collapsed_nodes

    def _toggle_category(self, path: str) -> None:
        """السهم وحده يفتح ويطوي: النقر على البطاقة يُرشّح كما كان."""
        collapsed = self._collapsed_categories()
        if path in collapsed:
            collapsed.discard(path)
        else:
            collapsed.add(path)
        self._refresh_sidebar()

    def _visible_nodes(
        self, nodes: list[CategoryNode], depth: int = 0
    ) -> list[tuple[CategoryNode, int]]:
        """العقد المرئية بترتيب الشجرة: أبناء العقدة المطوية لا تُعرض."""
        collapsed = self._collapsed_categories()
        visible: list[tuple[CategoryNode, int]] = []
        for node in nodes:
            visible.append((node, depth))
            if node.children and node.path not in collapsed:
                visible.extend(self._visible_nodes(node.children, depth + 1))
        return visible

    def _category_tile(
        self,
        category: str | None,
        label: str,
        count: int,
        icon: ft.IconData,
        *,
        depth: int = 0,
        has_children: bool = False,
        expanded: bool = False,
        tooltip: str | None = None,
        mark: str | None = None,
    ) -> ft.Container:
        """بطاقة تصنيف في الشجرة: النقر على الاسم يُرشّح، والسهم وحده يفتح ويطوي.

        المسافة البادئة تُبنى بعنصر فارغ في أول الصف لا بحشوة: الصف يُرسم من
        اليمين إلى اليسار، والحشوة اليمنى تعني جهة مختلفة في كل اتجاه.

        والاسم زرّ لا حاوية: الحاوية لا تحمل عقدة تركيز في Flutter، فكان Tab
        يتجاوز الشجرة كلها. والسهم وقائمة التصنيف خارج الزر حتى لا يبتلع أحدهما
        نقرة الآخر.
        """
        selected = self.active_category == category
        count_text = ft.Text(str(count), size=11, color=MUTED, tooltip=tooltip)
        # علامة صغيرة على البطاقة نفسها حين لا يشهد فحصٌ للرقم: التلميح لا
        # يُقرأ إلا بيد، والحالة الوحيدة التي تستحق أن تُرى بلا لمس هي رقم
        # لا سند له. والعلامة على كل بطاقة تصير ضجيجاً في يوم عادي.
        mark_text = ft.Text(mark, size=11, color=DANGER, tooltip=tooltip) if mark else None
        tile = ft.Container(
            border_radius=10,
            bgcolor="#EFF6FF" if selected else None,
            padding=ft.Padding.symmetric(horizontal=6, vertical=2),
        )
        resting = tile.border

        def activate() -> None:
            self._select_category(category)

        action = activate

        def ring(on: bool) -> None:
            self._focus_action = (
                action if on else (None if self._focus_action is action else self._focus_action)
            )

            def draw() -> None:
                tile.border = ft.Border.all(2, PRIMARY) if on else resting
                with contextlib.suppress(Exception):
                    tile.update()

            self.on_ui_thread(draw)

        name_button = ft.TextButton(
            content=ft.Row(
                [
                    ft.Icon(icon, size=17, color=PRIMARY if selected else "#94A3B8"),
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
                    *([mark_text] if mark_text is not None else []),
                ],
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            expand=True,
            on_click=lambda _event, value=category: self._select_category(value),
            on_focus=lambda _event: ring(True),
            on_blur=lambda _event: ring(False),
            style=ft.ButtonStyle(
                padding=ft.Padding.symmetric(horizontal=2, vertical=0),
                bgcolor=ft.Colors.TRANSPARENT,
                overlay_color=ft.Colors.TRANSPARENT,
                shape=ft.RoundedRectangleBorder(radius=8),
            ),
        )
        row: list[ft.Control] = []
        if category is not None:
            row.append(ft.Container(width=depth * 14))
            if has_children:
                row.append(
                    ft.IconButton(
                        ft.Icons.EXPAND_MORE if expanded else ft.Icons.CHEVRON_LEFT,
                        icon_size=16,
                        tooltip="طي" if expanded else "فتح",
                        on_click=lambda _event, value=category: self._toggle_category(value),
                    )
                )
            else:
                row.append(ft.Container(width=28))
        row.append(name_button)
        if category is not None:
            row.append(self._category_menu(category))
        tile.content = ft.Row(row, spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return tile

    def _category_menu(self, category: str) -> ft.Control:
        """إعادة تسمية أو حذف: الفعلان على التصنيف نفسه، من مكانه."""
        return ft.PopupMenuButton(
            icon=ft.Icons.MORE_VERT,
            icon_size=16,
            tooltip="خيارات التصنيف",
            items=[
                ft.PopupMenuItem(
                    content="إعادة تسمية",
                    icon=ft.Icons.DRIVE_FILE_RENAME_OUTLINE,
                    on_click=lambda _event=None, value=category: self._rename_category_dialog(
                        value
                    ),
                ),
                ft.PopupMenuItem(
                    content="حذف التصنيف",
                    icon=ft.Icons.DELETE_OUTLINE,
                    on_click=lambda _event=None, value=category: self._delete_category_dialog(
                        value
                    ),
                ),
            ],
        )

    def _rename_category_dialog(self, category: str) -> None:
        """إعادة التسمية من مكانها: الصور تتبع الاسم الجديد."""
        field = ft.TextField(
            label="الاسم الجديد",
            value=category,
            autofocus=True,
            border=self._input_border(),
        )

        def save(_event) -> None:
            try:
                moved = self.library.rename_category(category, field.value or "")
            except (OSError, ValueError, sqlite3.Error) as exc:
                # إعادة التسمية تنقل مجلداً وتكتب الفهرس: الفشل قد يكون OSError (مجلد مقفول
                # أو قرص ممتلئ) لا ValueError. وكان يخرج من هنا بلا كلمة.
                field.error = describe_io_error(exc)
                field.update()
                return
            new_name = field.value.strip().strip("/")
            current = self.active_category
            if current == category:
                self.active_category = new_name
            elif current and current.startswith(category + "/"):
                self.active_category = new_name + current[len(category) :]
            self.close_dialog()
            self._refresh_sidebar()
            self.show_library(restore=False)
            if moved:
                said = f"أصبح اسم التصنيف «{new_name}»، وانتقلت معه {photo_count(moved)}"
            else:
                # تصنيف بلا صور: «وانتقلت معه لا صور» تُقرأ كفشل في نهاية
                # إعادة تسمية نجحت، ولها حالتها.
                said = f"أصبح اسم التصنيف «{new_name}»، ولا صور فيه"
            # إعادة تسمية أكملت محاولة انقطعت ليست كالتي نجحت أول مرة: الصور
            # التي وجدت في مكانها الجديد تُقال، وإلا صار الإصلاح غير مرئي ولا
            # تاريخ لانقطاعه يُقرأ. والفعل مبني للمجهول كما في بقية كلام
            # التطبيق («نُقلت»، «حُذفت»، «أُعيد»)، فلا يُسأل من أكمل.
            # الدليل على انقطاع سابق هو أن المجلد القديم لم يكن هناك، لا أن
            # صفوفاً وجدت في مكانها: في إعادة تسمية عادية كل الصفوف كذلك، فكان
            # السطر يقول «استُكملت إعادة تسمية كانت قد انقطعت» في كل مرة.
            report = getattr(self.library, "last_rename", None)
            gone = list(getattr(report, "gone", None) or []) if report is not None else []
            if gone:
                # صفّها انتقل مع التصنيف وملفها ليس على القرص: يُقال، وإلا حسب
                # القارئ أن كل صورة انتقلت بملفها.
                said += (
                    f"، ومنها {photo_count(len(gone))} ملفها غائب من القرص:"
                    f" «{Path(gone[0]).name}» — انتقل صفّها وبياناتها محفوظة"
                )
            if report is not None and getattr(report, "resumed", False):
                said += " (استُكملت إعادة تسمية كانت قد انقطعت)"
            self._toast(said)

        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("إعادة تسمية التصنيف"),
                content=ft.Column(
                    [
                        field,
                        ft.Text(
                            "ينتقل المجلد ومعه الصور والمصغرات، ويُحدَّث الفهرس في خطوة واحدة.",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    tight=True,
                    spacing=10,
                ),
                actions=[
                    ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                    ft.FilledButton("إعادة التسمية", on_click=save),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _delete_category_dialog(self, category: str) -> None:
        """باب حوار حذف التصنيف محروس: عدّه وأسماؤه تُقرأ قبل بناء الحوار.

        قيس (14:29): ``category_counts`` و``categories`` تُقرأ قبل أن يُبنى
        الحوار؛ فإن كان الفهرس مشغولاً خرج الاستثناء من المعالج، فبند «حذف
        التصنيف» لا يفتح شيئاً ولا يقول لماذا.
        """
        try:
            self._build_delete_category_dialog(category)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار حذف التصنيف", exc, f"«{category}»"))

    def _build_delete_category_dialog(self, category: str) -> None:
        """الحذف يقول ما سيحدث قبل أن يحدث: العدد والأسماء والمصير."""
        photos = self.library.category_counts().get(category, 0)
        sub = [other for other in self.library.categories() if other.startswith(category + "/")]
        lines: list[ft.Control] = [
            ft.Text(f"هل تريد حذف التصنيف «{category}»؟"),
            ft.Text(
                f"{photo_count(photos)} فيه ستُنقل إلى السلة، وتُسترجع من «السلة» في الشريط الجانبي.",
                size=12,
                color=TEXT,
            ),
        ]
        if sub:
            lines.append(
                ft.Text(
                    f"ومعه {category_count(len(sub))} فرعية: " + "، ".join(sub),
                    size=11,
                    color=MUTED,
                )
            )

        def confirm(_event) -> None:
            self.close_dialog()
            self._apply_delete_category(category)

        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("حذف التصنيف"),
                content=ft.Column(lines, tight=True, spacing=10),
                actions=[
                    ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                    ft.FilledButton(
                        "حذف",
                        on_click=confirm,
                        style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                    ),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _count_text_of(self, tile: ft.Container) -> ft.Text:
        """نص العدد في آخر زر الاسم داخل بطاقة التصنيف، ليُحدَّث بلا إعادة بناء.

        العدد صار داخل زر الاسم (الاسم زرّ ليصل إليه Tab)، فآخر عنصر في الصف
        هو قائمة التصنيف لا النص؛ والموضع الذي يُحدَّث هو آخر عنصر في صف الزر.
        """
        row = tile.content
        assert isinstance(row, ft.Row), "بطاقة التصنيف بلا صف"
        button = next((c for c in row.controls if isinstance(c, ft.TextButton)), None)
        assert button is not None, "بطاقة التصنيف بلا زر اسم"
        inner = button.content
        assert isinstance(inner, ft.Row), "زر الاسم بلا صف"
        last = inner.controls[-1]
        assert isinstance(last, ft.Text), "آخر عنصر في زر الاسم ليس نصاً"
        return last

    def _select_category(self, category: str | None) -> None:
        self.active_category = category
        self.show_library(restore=False)

    def _count_line(self) -> str:
        """سطر العدّ: يقول إنه عدّ ما عُرض لا عدّ ما في المكتبة."""
        scope = self._scope_label()
        suffix = self._hidden_duplicates_suffix()
        # كل تصفية على هذا السطر برقمها. والرقم هو عدد المعروض نفسه حين تكون
        # التصفية مفعّلة: العرض **هو** تلك المجموعة، ورقم يخالف المعروض يكون
        # ادّعاءً عن صور لا تُرى. وكانت هاتان بلا رقم بينما «بدون المكرر» برقم:
        # ثلاثة توكنات على سطر واحد، اثنان برقم وواحد لا، وهو عيب في السطر.
        if self.no_thumb_only:
            suffix += f" · بلا مصغرة: {photo_count(self._total)}"
        if self.guessed_date_only:
            suffix += f" · تاريخ مخمَّن: {photo_count(self._total)}"
        if self.query.strip():
            return (
                f"النتائج في «{scope}»: {result_count(self._total)}{suffix}"
                f"{self._search_index_note()}{self._missing_search_note()}"
            )
        return (
            f"المعروض في «{scope}»: {photo_count(self._total)}{suffix}"
            f"{self._gone_files_note()}"
        )

    def _search_index_note(self) -> str:
        """يقول إن البحث الآن بالأسماء والمسارات لأن فهرس البحث لم يجهز بعد.

        قبل بناء الفهرس يبحث البرنامج في الأسماء والمسارات، وبعده في الفهرس:
        نتيجة تختلف بحسب ثانية من الإقلاع، فإن لم تُقل يظنّ صاحبها أن بحثه
        علِق أو أن صوره ضاعت (قيس 00:51: «src» صفر قبل الفهرس، و2000 بعده).
        """
        if not self.library.search_index_pending():
            return ""
        return " · البحث الآن في الأسماء والمسارات حتى يجهز فهرس البحث"

    def _hidden_duplicates_suffix(self) -> str:
        """كم أخفى «إخفاء المكرر» برقم، لا «هناك المزيد».

        «بدون المكرر» وحدها تقول إن تصفيةً تعمل ولا تقول ماذا أخذت. والفرق بين
        عدّ ما طابق وعدّ ما عُرض هو المحجوب في هذا العرض بعينه (تصنيفاً وبحثاً)،
        لا في المكتبة كلها.
        """
        if not self.hide_duplicates:
            return ""
        shown = self._total
        matched = self.library.count_matching(self.active_category, self.query, None)
        hidden = max(0, matched - shown)
        if not hidden:
            # لم يُخفَ شيء: لا سطر يقول «بدون المكرر» بلا رقم، فالقارئ يسأل
            # «وكم أخفى؟». والفلتر نفسه ظاهر في شريطه.
            return ""
        return f" · بدون المكرر: {photo_count(hidden)}"

    def _gone_files_note(self) -> str:
        """كم بطاقة معروضة ملفها ليس على القرص: من البطاقات المرسومة وحدها.

        «المعروض: 3 صور» صحيح حرفياً، ويُقرأ «عندي 3 صور» — وبطاقة منها قد
        تكون لملف ذهب. فيُقال العدد معه، ولا يظهر إلا حين يكون أكبر من صفر:
        «، منها ملف واحد غائب». والعدّ يقع على ما رُسم، لا على المكتبة كلها:
        السؤال عن القرص لكل صورة في مكتبة من مئة ألف ثمن بلا فائدة.
        """
        entries = getattr(self, "_rendered_entries", None)
        if not entries:
            return ""
        gone = sum(1 for entry in entries if not file_is_there(entry))
        if not gone:
            return ""
        return f"، منها {missing_files_phrase(gone)}"

    def _missing_search_note(self) -> str:
        """ما طابق البحث في الصور المعروفة الغياب: البحث لا يمشي عليها.

        البحث يقرأ الصور الموجودة (status='ok')، فصورة عرف الفهرس أن ملفها ذهب
        لا تظهر في نتيجة بحثها — والعدّ يقول صفراً بلا كلمة، فيظنّ من يبحث عن
        صورة يتذكّرها أنها ليست في مكتبته. وهي فيه: اسمها وتاريخها وقصّها
        محفوظة، ولها تحذير في أعلى الشاشة. فيُقال العدد هنا.
        """
        if not self.query.strip():
            return ""
        matching = self.library.count_matching(self.active_category, self.query, None, "missing")
        if not matching:
            return ""
        return f" · وفي المفقود {photo_count(matching)} مطابقة"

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
            except (OSError, ValueError, sqlite3.Error) as exc:
                # الإنشاء يكتب مجلداً على القرص ويكتب الفهرس: خطؤه قد يكون OSError أو فهرساً مقفلاً.
                field.error = describe_io_error(exc)
                field.update()
                return
            self.close_dialog()
            self.active_category = category
            self.show_library()
            self._toast(f"تم إنشاء التصنيف «{category}»")

        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("تصنيف جديد"),
                content=field,
                actions=[
                    ft.TextButton(
                        "إلغاء",
                        on_click=lambda _event: self.close_dialog(),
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
        """ينفّذ البحث بعد توقف الكتابة، ويعود إلى حلقة الواجهة قبل لمسها.

        كان يُحدَّث من خيط المؤقّت مباشرةً: تعديل يصل من خيط ليس الخيط الذي
        يرسم، فيُسقطه العميل («dropped a patch») ويبقى ما على الشاشة لا يطابق
        ما في التطبيق، بلا رسالة تشرح ذلك.
        """
        self.on_ui_thread(self._refresh_after_search)

    def _refresh_after_search(self) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self._refresh_list(update=True, keep_position=False)

    def _clear_search(self) -> None:
        """يمسح خانة البحث ويعيد القائمة كاملة."""
        self.query = ""
        self.search_field.value = ""
        self._refresh_list(keep_position=False)
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.search_field.update()

    def _no_thumb_paths(self) -> list[str]:
        """الصور بلا مصغرة: آخر رقم معروف، بلا قياس على القرص في كل رسم.

        القياس على القرص يقع عند تفعيل الشريحة (``_on_toggle_no_thumb``)،
        لأن ذاك هو حيث يهمّ المستخدم أن يرى ما حُذف فعلاً. وبين التفعيل وحذف
        ملف من خارج التطبيق يمكن أن يكون الرقم قديماً - مقايضة مكتوبة في
        ``core.paths_without_thumbnail`` لا متروكة لتُكتشف.
        """
        return self.library.paths_without_thumbnail()

    def _retry_missing_thumbs(self, _event=None) -> None:
        """باب الزرّ محروس: المسح والقياس قبل الحلقة أيضاً يقرآن الفهرس.

        قيس (14:53): ``clear_thumb_failures`` و``paths_without_thumbnail`` كانا
        قبل ``try`` الحلقة، فالشرح هنا يقول «صار يُقال ويُوقَف» وقفل الفهرس في
        أوّلهما كان يخرج من المعالج بلا كلمة. الحارس الآن على الباب كله.
        """
        try:
            self._run_missing_thumbs()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("إعادة صنع المصغرات", exc))

    def _run_missing_thumbs(self) -> None:
        """الطريق إلى خارج الفلتر: مصغرة مفقودة أو مسجّلة فشلاً تُصنع الآن.

        ما يُنهي الحلقة: دفعة لا تُنتج مصغرة واحدة، لا «حتى لا تبقى صورة
        ناقصة». والفرق ليس لفظياً - الدفعة التي لا تُنتج شيئاً تعني أن كل ما
        فيها إما سُجّل فشلاً دائماً (فخرج من ``next_missing_thumbs``) وإما
        تعذّر تعذّراً عابراً (فلا يُسجَّل، ويُعاد في الطابور بمهلته). وصورة
        تالفة دائماً تُسجَّل فشلاً في أول محاولة، فتخرج من القائمة، فتنتهي
        الحلقة بدل أن تدور عليها.

        والحدّ الأعلى صريح: كل دورة تنجح فيها صورة تُخرجها من القائمة، فعدد
        الدورات لا يتجاوز عدد الصور الناقصة في البداية، ولو نجحت واحدة في كل
        دورة. والدورة التي تفشل كلها تنتهي بالشرط الأول.

        والفشل هنا كان يُسقط الإجراء كله: قفل فهرس في أثناء تسجيل فشل يخرج من
        هذه الدالة، فلا تُقال الكلمة ولا يُحدَّث العرض. صار يُقال ويُوقَف.
        """
        # السجلّ يُمسح أولاً، وإلا تخطّى الزر الصور التي يضغطه المستخدم من
        # أجلها: ``next_missing_thumbs`` يستثني كل صفّ له سطر في
        # ``thumb_failures``. فصورة فشلت أمس وأُصلحت اليوم تُعاد الآن، وصورة
        # ما زالت تالفة تفشل مرة أخرى وتُسجَّل - إعادة صادقة لا صامتة.
        self.library.clear_thumb_failures()
        made = 0
        planned = len(self.library.paths_without_thumbnail())
        rounds = 0
        while rounds <= planned:
            rounds += 1
            try:
                step = self.library.fill_missing_thumbs(50, include_vanished=True)
            except Exception as exc:  # noqa: BLE001 - يُقال السبب لا يُبتلع
                self._error(failure_text("إعادة صنع المصغرات", exc))
                break
            if not step:
                break
            made += step
        self._thumb_failures = self.library.thumb_failure_map()
        self._toast(f"أُعيد صنع مصغرات {photo_count(made)}." if made else "لم تُصنع مصغرة.")
        self._refresh_list(keep_position=False)
        self._refresh_alerts()

    def _no_thumb_label(self) -> str:
        """آخر عدد معروف. والحساب لا يجري في الرسم بل على خيط (انظر أدناه)."""
        if self._missing_count is None:
            return "بلا مصغرة (…)"
        return f"بلا مصغرة ({photo_count(self._missing_count)})"

    def _start_missing_thumbs_count(self) -> None:
        """يحسب عدد «بلا مصغرة» على خيط، والرسم يعرض آخر عدد معروف.

        القياس على القرص 27.1 مللي على ويندوز لـ3,000 صفّ (نحو 217 لـ24,000).
        فلو جرى في الرسم لانتقل التجميد من كل نقرة إلى أول رسم بعد كل تغيير -
        وهو ليس إصلاحاً. فالحساب هنا، والنتيجة تصل حين تصل.
        """
        if self._missing_busy:
            return
        self._missing_busy = True

        version = self.library.write_version

        def work() -> None:
            paths: list[str] | None = None
            try:
                paths = self.library.paths_without_thumbnail(verify_disk=True)
            except Exception:  # noqa: BLE001 - فشل القياس يُبقي العدد القديم
                paths = None

            def done() -> None:
                self._missing_busy = False
                if paths is None:
                    return
                changed = self._missing_count != len(paths)
                self._missing_count = len(paths)
                self._missing_count_version = version
                chip = getattr(self, "_no_thumb_chip", None)
                if chip is not None:
                    with contextlib.suppress(Exception):
                        chip.label = self._no_thumb_label()
                        chip.update()
                if changed:
                    # الشريط يقرأ العدد نفسه الذي تقرأه الشريحة: إن تغيّر بعد
                    # القياس فالشريط يُعاد بناؤه، وإلا بقي الرقمان يفترقان حتى
                    # أول تحديث آخر - وهو العيب نفسه بفارق ثوانٍ.
                    with contextlib.suppress(Exception):
                        self._refresh_alerts()
                # والفلتر مفتوح: القائمة نفسها تغيّرت، فلا يكفي العدد. النسخة
                # كُتبت فوق، فرسم القائمة لا يطلب حساباً جديداً (لا دورة).
                if changed and self.no_thumb_only:
                    with contextlib.suppress(Exception):
                        self._refresh_list(keep_position=True)

            self.on_ui_thread(done)

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # pragma: no cover - صفحة بلا خيوط
            work()
        else:
            runner(work)

    def _guessed_date_label(self) -> str:
        return f"تاريخ مخمَّن ({photo_count(len(self._guessed_date_paths()))})"

    def _date_disagreement_note(self) -> str:
        """كم صورة يخالف تاريخُ اسمها تاريخَ صورتها: الرقم الذي يقرر الأسبقية.

        يُحسب عند بناء الشريحة مرة، ويُخزَّن مع المكتبة، لأن تلميحاً يمشي على
        الفهرس كله في كل رسم مشكلة جديدة مقابل جواب لا يُحتاج فوراً.
        """
        disagreeing, considered = self.library.count_date_disagreements()
        if not considered:
            return "لا صورة لها تاريخ في اسمها وبيانات في صورتها، فلا خلاف يمكن قياسه"
        return (
            f"تاريخ الاسم يخالف تاريخ الصورة في {photo_count(disagreeing, accusative=True)}"
            f" من {photo_count(considered, accusative=True)} لها تاريخ في الاسم وبيانات في الصورة"
        )

    def _guessed_date_paths(self) -> list[str]:
        """الصور التي تاريخها مخمَّن: القاعدة في ``core.GUESSED_DATE_SOURCES``."""
        return self.library.paths_with_guessed_date()

    def _on_toggle_guessed_date(self, event) -> None:
        self.guessed_date_only = bool(event.control.value)
        event.control.label = self._guessed_date_label()
        self._refresh_list(keep_position=False)
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            event.control.update()

    def _on_toggle_no_thumb(self, event) -> None:
        self.no_thumb_only = bool(event.control.value)
        # هنا تُستعاد حقيقة القرص، لكن على خيط: التفاعل يهمّه الرقم الصادق،
        # والرسم لا ينتظر القياس.
        self._start_missing_thumbs_count()
        event.control.label = self._no_thumb_label()
        self._refresh_list(keep_position=False)
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            event.control.update()

    def _on_toggle_duplicates(self, event) -> None:
        self.hide_duplicates = bool(event.control.value)
        self._refresh_list(update=True, keep_position=False)

    def _refresh_list(self, update: bool = True, keep_position: bool = True) -> None:
        """يعيد بناء الشبكة من موضعها، أو من أولها إذا تغيّر ما يُعرض.

        العودة من التفاصيل كانت تبني الصفحة الأولى دائماً: من فتح الصورة رقم
        400 وضغط «رجوع» وجد نفسه عند أول صفحة، وكل ما حمّله قبلها ضاع، فكل
        صورة يفتحها من عمق المجلد تكلّفه تمريراً من جديد. و``keep_position``
        False لما يتغيّر فيه العرض نفسه: بحث آخر، أو مجلد آخر، أو «إخفاء المكرر».
        """
        wanted = getattr(self, "_loaded", 0) if keep_position else 0
        if not keep_position:
            self._scroll_offset = 0.0
        self._exclude = self.library.dedupe_excluded() if self.hide_duplicates else []
        self._loaded = 0
        self._card_slots.clear()
        self._badges.clear()
        # التحديد لا يُمسح بتغيير العرض: مسحه كان يُلقي عمل المستخدم بلا كلمة
        # (يحدّد ما يجده، يكتب المصطلح التالي، فيضيع ما حدّده).
        self._thumb_failures = self.library.thumb_failure_map()
        # عمل خلفي (مصغرات) يكتب في الفهرس: العدد المخزَّن صار قديماً، ويُطلب
        # من جديد على خيط - والرسم لا ينتظره.
        if self._missing_count_version != self.library.write_version:
            self._start_missing_thumbs_count()
        page, total = self._view_page(0, max(wanted, PAGE_SIZE))
        self._total = total
        self._loaded = len(page)
        self._fill_grid(page, append=False)
        self._sync_list_area()
        # النصّ يقول عن أي شيء يتكلّم: «14 صورة في «الكل»» تُقرأ «في مكتبتي 14
        # صورة»، وهي كذب إن كان في المكتبة أكثر (فلتر مفتوح، أو صور بلا مصغرة).
        # وهذا العدّ يعدّ ما اختير للعرض لا ما على القرص، فيُسمّى بذلك: المعروض.
        self.count_text.value = self._count_line()
        self._refresh_sidebar()
        if update:
            self.list_area.update()
            self.count_text.update()

    def _refresh_sidebar(self) -> None:
        """أرقام الشريط الجانبي تتجدّد مع القائمة، لا عند إعادة بناء الصفحة وحدها.

        القائمة كانت تُبنى والأرقام تبقى على حالها: بعد حذف دفعة يُعلن الشاشة
        «نُقلت 3 صور إلى السلة» ويبقى الشريط يقول «السلة 0». المسارات التي
        تنتهي بـ show_library تُعيد بناء الشريط فتظهر صحيحة، وما ينتهي بـ
        _refresh_list وحده كان يعرض رقماً قديماً.
        """
        if getattr(self, "_sidebar_cache", None) is None:
            return
        # يُعاد البناء عند تغيّر الشكل (طيّ عقدة، إخفاء القسم)، وإلا رجع الكاش
        # نفسه: تعديل الأرقام وحده كان يترك الشجرة كما هي فلا يظهر الطي أبداً.
        rebuilt = self._build_sidebar()
        host = getattr(self, "sidebar_host", None)
        if host is not None and host.content is not rebuilt:
            host.content = rebuilt
        texts = self._sidebar_cache[2]
        counts = self.library.category_counts()
        all_text = texts.get("all")
        if all_text is not None:
            all_text.value = str(self.library.summary_counts()["ok"])
        for category, control in texts.items():
            if category in {"all", "trash", "dupes"}:
                continue
            control.value = str(counts.get(category, 0))
        for key, value in (
            ("trash", self.library.count("trashed")),
            ("dupes", None),
        ):
            text = texts.get(key)
            if text is None:
                continue
            if key == "dupes":
                state = self.library.duplicate_groups_state()
                text.value = self._dupe_count_text(state)
                text.tooltip = self._dupe_tooltip(state)
            else:
                text.value = str(value)
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            if host is not None:
                host.update()
            else:
                rebuilt.update()

    def _append_page(self, update: bool = True) -> None:
        """يضيف الصفحة التالية إلى الشبكة."""
        if self._loaded >= self._total:
            return
        # نفس مسار الصفحة الأولى: نتيجة البحث محفوظة في المكتبة، فالصفحة
        # التالية لا تعيد مسح الجدول.
        page, _total = self._view_page(self._loaded, PAGE_SIZE)
        if not page:
            self._loaded = self._total
            return
        self._loaded += len(page)
        self._fill_grid(page, append=True)
        self._sync_list_area()
        if update:
            self.list_area.update()

    def _grid_width(self) -> float:
        """عرض المساحة المتاحة للصور: النافذة ناقص الشريط الجانبي وإطار الصفحة."""
        page_width = getattr(self.page, "width", None) or 1200
        sidebar = 270 if self._categories_section_open() else 52
        return max(float(page_width) - sidebar - GRID_CHROME, 240.0)

    def _fill_grid(self, entries: list[Entry], *, append: bool) -> None:
        """يضع صفحة في المساحة: بطاقات مباشرة، أو صفوفاً مبرَّرة."""
        # البطاقات المرسومة تُحفظ: سطر العدّ يسأل القرص عنها وحدها، لا عن
        # المكتبة كلها. رسم صفحة هو اللحظة التي نعرف فيها ما على الشاشة.
        if not append:
            self._rendered_entries = []
        self._rendered_entries.extend(entries)
        if self._thumb_fit() == THUMB_FIT_JUSTIFIED:
            self._append_justified(entries, append=append)
            return
        if not append:
            self.grid.controls = []
        self.grid.controls.extend(self._card(entry) for entry in entries)

    def _append_justified(self, entries: list[Entry], *, append: bool) -> None:
        """يبني صفوفاً تملأ العرض من نسب الصور نفسها.

        الصف الأخير يبقى معلّقاً حتى تصل صور أخرى: حدوده تعتمد على ما بعده،
        ورسمه قبل ذلك يترك صفاً قصيراً في وسط الصفحة. ويُرسم عند آخر صفحة.
        """
        if not append:
            self.grid.controls = []
            self._justified_pending = []
        pending: list[Entry] = getattr(self, "_justified_pending", [])
        items = pending + list(entries)
        aspects = [
            self.aspects.aspect(
                entry.rel_path,
                self.library.fit_thumbnail(entry) or Path(picture_source(entry)),
            )
            for entry in items
        ]
        rows = pack_rows(aspects, self._grid_width(), JUSTIFIED_TARGET_HEIGHT, JUSTIFIED_GAP)
        if not rows:
            self._justified_pending = items
            return
        for row in rows[:-1]:
            self.grid.controls.append(self._justified_row(items, row))
        tail = rows[-1]
        self._justified_pending = [items[index] for index in tail.indices]
        if getattr(self, "_loaded", 0) >= getattr(self, "_total", 0):
            self.grid.controls.append(self._justified_row(items, tail))
            self._justified_pending = []

    def _justified_row(self, items: list[Entry], row: JustifiedRow) -> ft.Control:
        tiles: list[ft.Control] = [
            self._card(items[index], justified=True, size=(width, row.height))
            for index, width in zip(row.indices, row.widths, strict=True)
        ]
        return ft.Row(tiles, spacing=JUSTIFIED_GAP)

    def _on_page_resize(self, _event=None) -> None:
        """عرض النافذة يتغيّر: الصفوف تُحسب من العرض، فتُعاد لا تُترك مقطوعة."""
        self._rebuild_narrow_parts()
        if self._thumb_fit() != THUMB_FIT_JUSTIFIED:
            return
        now = time.monotonic()
        if now - getattr(self, "_resize_at", 0.0) < 0.4:
            return
        self._resize_at = now
        if getattr(self, "current", None) is None:
            self._refresh_list()

    def _rebuild_narrow_parts(self) -> None:
        """الترويسة وصفّ العدّ يُعادان عند عبور حدّ الضيق، لا الشاشة كلها."""
        if getattr(self, "_header_narrow_state", None) == self._header_narrow():
            return
        header = getattr(self, "header_host", None)
        if header is None:  # pragma: no cover - شاشة لم تُبنَ بعد
            return
        header.content = self._build_header()
        filters = getattr(self, "filter_host", None)
        if filters is not None:
            filters.content = self._build_filter_area()
        with contextlib.suppress(Exception):  # pragma: no cover - صفحة بلا حدث
            self.page.update()

    def _grid_control(self) -> ft.Control:
        """الشبكة داخل مستمع مفاتيح، والمستمع حولها لا حول الجذر.

        التركيز يقع على بطاقة داخل الشبكة، فيمرّ المفتاح من فوقها إلى هذا
        المستمع. ووُضع هنا لأن الشبكة وحدها محدودة الارتفاع: مستمع حول الجذر
        يسلب الصفحة ارتفاعها المحدود، فينطبق الشريط الجانبي على عرضه ولا يُرسم
        منه بكسل واحد (docs/measuring-ui.md).
        """
        return ft.KeyboardListener(content=self.grid, expand=True, on_key_down=self._on_key_down)

    def _sync_list_area(self) -> None:
        if self.no_thumb_only and self._total:
            # الفلتر يقول كم صورة، وهذا يقول كيف تخرج منها.
            self.list_area.controls = [
                ft.Row(
                    [
                        ft.Text(
                            f"{photo_count(self._total)} بلا مصغرة على القرص.",
                            size=12,
                            color=TEXT,
                        ),
                        ft.Container(expand=True),
                        ft.TextButton(
                            "أعد صناعة المصغرات",
                            icon=ft.Icons.AUTO_FIX_HIGH,
                            on_click=self._retry_missing_thumbs,
                            style=ft.ButtonStyle(color=PRIMARY),
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self._grid_control(),
            ]
            return
        if self._loaded == 0:
            self.list_area.controls = [self._empty_state()]
        elif self.select_mode:
            self.list_area.controls = [
                self._selection_bar(),
                self._grid_control(),
                self._footer(),
            ]
        else:
            self.list_area.controls = [self._grid_control(), self._footer()]
        # شريط التحديد وحالة الفراغ يُركّبان هنا بعد الإطار، فلا يمرّان على
        # `_page_shell`: أزرارهما الكاتبة تُعطّل عند التركيب نفسه.
        self.grey_out_writers(self.list_area.controls)

    # -- التحديد المتعدد ---------------------------------------------------

    def _on_capture(self, _event) -> None:
        """يخفي البرنامج وتفتح نافذة tk لاختيار منطقة، ثم يبحث في المكتبة.

        الطبقة الشفافة داخل Flet لم تستقبل الفأر على ويندوز (ألفا صفر يمرّر
        الفأر إلى ما تحته)، فصار الاختيار بنافذة tk كبرنامجه الذي يعمل عنده.
        """
        flow = CaptureFlow(
            self.page,
            self.library,
            on_pick=self._on_capture_pick,
            on_ui=self.on_ui_thread,
            toast=lambda message, error: self._toast(message, error=error),
            recorder=recorder.Recorder(),
            dpi_mode=capture.AWARENESS_MODE,
            opened_at=time.monotonic(),
        )
        self._capture_flow = flow
        flow.start()

    def _on_colour_tool(self, _event) -> None:
        """أداة مقارنة الألوان: مربعات لون، واحد أصل، والباقي يُقاس إليه."""
        view = getattr(self, "_colour_tool", None)
        if view is None:
            view = ColourToolView(
                self.page,
                tool=ColourTool(),
                on_pick=self._pick_tool_colour,
                on_close=self._forget_colour_tool,
            )
            self._colour_tool = view
        view.open()

    def _forget_colour_tool(self) -> None:
        self._colour_tool = None

    def _pick_tool_colour(self, index: int) -> None:
        """التقاط لون لمربع: النافذة تُخفى، يُسحب مستطيل، ويُقرأ متوسطه."""
        flow = ColourPickFlow(
            self.page,
            on_picked=lambda rgb, message: self._tool_colour_picked(index, rgb, message),
            on_ui=self.on_ui_thread,
        )
        self._colour_pick = flow
        flow.start()

    def _tool_colour_picked(
        self, index: int, rgb: tuple[int, int, int] | None, message: str
    ) -> None:
        view = getattr(self, "_colour_tool", None)
        if rgb is not None:
            if view is not None:
                view.set_colour(index, rgb)
            return
        if message:
            # سبب من طبقة الالتقاط: جملة عربية بلا استثناء، وسطرها هنا.
            failure_log.record("التقاط لون", None, detail=message)
            self._toast(message, error=True)

    def _on_capture_pick(self, rel_path: str) -> None:
        """اختار نتيجة من الطبقة: نبحث عن اسمها في القائمة."""
        name = Path(rel_path).name
        self.query = name
        # مربع البحث قد لا يكون مبنيّاً بعد؛ الاستعلام نفسه مضبوط، والشاشة
        # تُرسم بعده فتقرأه.
        with contextlib.suppress(Exception):
            self.search_field.value = name
        self.show_library(restore=False)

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

    def _hidden_in_selection(self) -> int:
        """كم صورة محددة خارج العرض الحالي: تُقال قبل أي إجراء لا رجعة فيه."""
        if not self.selected:
            return 0
        visible = self.library.count_selected_in_view(
            list(self.selected), self.active_category, self.query, self._exclude
        )
        return max(0, len(self.selected) - visible)

    def _reveal_selection(self, _event=None) -> None:
        """يعرض المحدد كله: يمسح الفلتر ولا يمسح التحديد."""
        self.query = ""
        self.active_category = None
        self.hide_duplicates = False
        self.no_thumb_only = False
        self.guessed_date_only = False
        with contextlib.suppress(Exception):  # pragma: no cover - حقل غير مبني
            self.search_field.value = ""
            self.search_field.update()
        self._refresh_list(keep_position=False)

    def _selection_bar(self) -> ft.Control:
        count = len(self.selected)
        hidden = self._hidden_in_selection()
        return ft.Container(
            bgcolor="#0F172A",
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=14, vertical=6),
            content=ft.Row(
                [
                    ft.Text(f"تم تحديد {count}", size=12, color="#FFFFFF"),
                    ft.Text(
                        f"منها {photo_count(hidden)} خارج هذا العرض",
                        size=11,
                        color="#FCA5A5",
                        visible=hidden > 0,
                    ),
                    ft.TextButton(
                        "أظهرها",
                        icon=ft.Icons.VISIBILITY_OUTLINED,
                        visible=hidden > 0,
                        on_click=self._reveal_selection,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    # بلا عنصر متمدد: صف يلتف يحتوي عنصراً متمدداً يمتد إلى
                    # ارتفاع الفراغ المتبقي ويغطي الشبكة بكتلة رمادية.
                    ft.TextButton(
                        f"حدّد كل ما في العرض ({photo_count(self._total)})",
                        icon=ft.Icons.SELECT_ALL,
                        tooltip="كل ما يعرضه الفلتر الآن، لا الصفحة المحمَّلة وحدها",
                        on_click=self._select_all_in_view,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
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
                        "نقل إلى تصنيف",
                        icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE,
                        on_click=self._batch_move_to_category,
                        style=ft.ButtonStyle(color="#FFFFFF"),
                    ),
                    ft.TextButton(
                        "صحّح التاريخ",
                        icon=ft.Icons.EVENT_OUTLINED,
                        on_click=self._batch_date_dialog,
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

    def _view_page(self, offset: int, limit: int) -> tuple[list[Entry], int]:
        """صفحة من العرض الحالي: مصدر واحد للتحديد وللرسم.

        كان الشرط مكتوباً في ثلاثة مواضع - هنا وفي ``_refresh_list`` وفي
        ``_append_page`` - فاختلاف نسخة عن أخرى يعني زرّاً يحدّد غير ما يُرى.
        والشرائح تُحسب في ``_view_paths`` وحدها، وهذه تقرأ منها.
        """
        if self.no_thumb_only or self.guessed_date_only:
            return self.library.page_of_paths(self._view_paths(), offset, limit)
        return self.library.page_with_total(
            offset,
            limit,
            self.active_category,
            self.query,
            self._exclude,
        )

    def _view_paths(self) -> list[str]:
        """مسارات ما يعرضه الفلتر الآن: الشرائح إن كانت، وإلا استعلام العرض."""
        if self.no_thumb_only or self.guessed_date_only:
            paths = self._no_thumb_paths() if self.no_thumb_only else None
            if self.guessed_date_only:
                guessed = self._guessed_date_paths()
                paths = (
                    guessed if paths is None else [path for path in paths if path in set(guessed)]
                )
            return list(paths or [])
        return self.library.paths_in_view(self.active_category, self.query, self._exclude)

    def _select_all_in_view(self, _event=None) -> None:
        """يحدّد كل ما في العرض، لا الصفحة المحمَّلة وحدها.

        الشبكة تحمل 120 صورة و«عرض المزيد» يضيف، فمن رأى شريحة تقول 400
        كان يحتاج 400 نقرة ليصل إليها. والعدد في الزرّ هو عدد العرض نفسه.
        """
        paths = self._view_paths()
        if not paths:
            self._toast("لا شيء في هذا العرض")
            return
        try:
            found = self.library.entries_for_paths(paths)
        except (OSError, ValueError, sqlite3.Error) as exc:
            # قيس (14:53): القراءة كانت بلا حارس، فالزرّ لا يحدّد شيئاً ولا يقول.
            self._error(failure_text("تحديد كل ما في العرض", exc))
            return
        self.selected = {entry.rel_path: entry for entry in found}
        self._refresh_list()

    def _batch_entries(self) -> list[Entry]:
        return list(self.selected.values())

    def _exit_select_mode(self) -> None:
        self.select_mode = False
        self.selected.clear()

    def _split_present(self, entries: list) -> tuple[list, list]:
        """يفصل ما ملفه في مكانه عمّا ذهب ملفه.

        الفعل على صورة غائبة لا يمكن أن ينجح (تدوير يحتاج قراءة، وتصدير يحتاج
        ملفاً، ونقل إلى السلة يحتاج ملفاً). فيُفصل قبل العمل، ويُقال في آخر
        السطر بالجملة نفسها التي تقولها البطاقة، بدل أن يفشل واحداً واحداً
        بصيغ مختلفة أو «ينجح» على صورة ليست هناك.
        """
        present = [entry for entry in entries if file_is_there(entry)]
        gone = [entry for entry in entries if not file_is_there(entry)]
        return present, gone

    @staticmethod
    def _gone_sentence(gone: list) -> str:
        """جملة الغائب وحدها: تُلحَق بسطر قبله، أو تُقال وحدها إن لم يكن قبله سطر."""
        if not gone:
            return ""
        verb = photo_verb("تُخطّي")
        if len(gone) == 1:
            return f"{verb} {photo_count(1)} «{photo_label(gone[0])}»: {GONE_FILE}"
        return (
            f"{verb} {photo_count(len(gone))}: {GONE_FILE}"
            f"، أوّلها «{photo_label(gone[0])}»"
        )

    def _gone_note(self, gone: list) -> str:
        said = self._gone_sentence(gone)
        return f"، و{said}" if said else ""

    def _batch_rotate(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        entries, gone = self._split_present(entries)
        self._exit_select_mode()
        if not entries:
            self._error(gone_batch_text("تدوير", gone))
            return
        bar, count, name, stop = self._batch_progress_dialog("تدوير المحدد", len(entries))
        progress = self._batch_progress(bar, count, name, stop)

        def finish(report) -> None:
            self.close_progress_dialog()
            self._refresh_list()
            if not report.done:
                if report.failure:
                    # رسالة مبنيّة هنا لا تمرّ بـ``failure_text``، فتُكتب في
                    # السجل من هنا وإلا كان فشل على الشاشة بلا سطر.
                    failure_log.record("تدوير الصور", None, report.failure_name, report.failure)
                    self._error(f"تعذّر تدوير {_failed_name(report)}: {report.failure}")
                elif report.cancelled:
                    # إيقاف قبل الصورة الأولى: الحوار أُغلق وفيه كانت الكلمة،
                    # فلو سكتنا لكان الضغط على «إيقاف» كأنه لم يقع.
                    self._toast(stopped_before_any("التدوير", "لم تُدوَّر صورة"))
                return
            if report.cancelled:
                message = (
                    f"أُوقف التدوير بعد {photo_count(report.rotated, accusative=True)}"
                    f" من {photo_count(report.planned, accusative=True)}،"
                    " وما دُوّر محفوظ كما هو"
                )
            elif report.failed:
                message = (
                    f"دُوّرت {photo_count(report.rotated)}،"
                    f" و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                    f" {_failed_name(report)}"
                    f" — {report.failure}"
                )
            else:
                message = f"دُوّرت {photo_count(report.rotated)}"
            message += self._gone_note(gone)
            if report.failed:
                self._error(message)
            else:
                self._toast(message)

        def work() -> None:
            try:
                report = self.library.rotate_entries(
                    entries, progress=progress, should_stop=stop.is_set
                )
            except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار مفتوحاً
                message = failure_text("تدوير الصور", exc)
                self.on_ui_thread(lambda: self._abort_progress(message))
                return
            self.on_ui_thread(lambda: finish(report))

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            work()
        else:
            runner(work)

    def _batch_crop(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        # الغائب يُفصل قبل الفتح كما في التدوير والتصدير والحذف: شاشة قصّ على
        # ملف ليس هناك تعرض صورة وتعمل على أخرى، والعدّاد يحسبها مقصوصة.
        entries, gone = self._split_present(entries)
        self._exit_select_mode()
        if not entries:
            self._error(gone_batch_text("قص", gone))
            return
        # القص يحتاج يداً على كل صورة: نمر عليها واحدة بعد الأخرى
        self.crop_queue = entries[1:]
        # العدد الكلي: من يقصّ عشرين صورة لا يعرف من الشاشة كم بقي له.
        # ويُعدّ ما سيُقصّ فعلاً، لا ما اختير: المقام يقيس الشيء الذي يسمّيه.
        self.crop_total = len(entries)
        self.show_crop(entries[0], return_to_detail=False)
        if gone:
            self._toast(self._gone_sentence(gone))

    def _batch_progress_dialog(
        self, title: str, total: int
    ) -> tuple[ft.ProgressBar, ft.Text, ft.Text, threading.Event]:
        return self.progress_dialog(title, total)

    def _batch_progress(
        self,
        bar: ft.ProgressBar,
        count: ft.Text,
        name: ft.Text,
        stop: threading.Event | None = None,
    ):
        return self.progress_reporter(bar, count, name, stop)

    def _batch_export(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        entries, gone = self._split_present(entries)
        self._exit_select_mode()
        if not entries:
            self._error(gone_batch_text("تصدير", gone))
            return
        bar, count, name, stop = self._batch_progress_dialog("تصدير المحدد", len(entries))
        progress = self._batch_progress(bar, count, name, stop)

        def finish(report) -> None:
            self.close_progress_dialog()
            self._refresh_list()
            if report.cancelled:
                message = (
                    f"أُوقف التصدير بعد {photo_count(report.written, accusative=True)}"
                    f" من {photo_count(report.planned, accusative=True)}. ما صُدّر مكتوب كما هو"
                )
            elif report.failed and not report.written:
                # لم يُكتب ملف واحد: «صُدّرت لا صور، وتعذّرت 3 صور» جملة تقول
                # ما لم يقع أولاً وتدفن السبب آخره، والفعل فيها لا يوافق
                # معدوده. حين لا يُكتب شيء يبدأ السطر بالفشل وسببه.
                message = (
                    f"تعذّر تصدير {photo_count(report.failed)}:"
                    f" {_failed_name(report)}"
                    f" — {report.failure}"
                )
            elif report.failed:
                message = (
                    f"صُدّرت {photo_count(report.written)}،"
                    f" و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                    f" {_failed_name(report)}"
                    f" — {report.failure}"
                )
            else:
                message = f"صُدّرت {photo_count(report.written)} إلى مجلد Edited"
            message += self._gone_note(gone)
            if report.renamed:
                # اسم في مجلد Edited لا يعرفه المستخدم: يُقال بدل أن يبحث عن
                # ملف باسم لا وجود له ويظنّ التصدير نقص.
                message += (
                    f"، منها {photo_count(len(report.renamed))} باسم آخر لأن الاسم"
                    f" كان مشغولاً، أوّلها {isolate_ltr(report.renamed[0])}"
                )
            if report.exif_lost:
                # الصورة تُكتب وبياناتها لا: الصمت هنا يعني أن المستخدم يبني
                # على ملف ناقص لا يعرف بنقصه.
                self._error(
                    f"{message}. ولم تُنقل بيانات EXIF في"
                    f" {photo_count(report.exif_lost, accusative=True)}: {report.exif_note}."
                    " الأصل لم يُمسّ، وبياناته كما هي فيه."
                )
                return
            if report.failed:
                self._error(message)
            else:
                self._toast(message)

        def work() -> None:
            try:
                report = self.library.export_entries(
                    entries, progress=progress, should_stop=stop.is_set
                )
            except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار مفتوحاً
                message = failure_text("تصدير الصور", exc)
                self.on_ui_thread(lambda: self._abort_progress(message))
                return
            self.on_ui_thread(lambda: finish(report))

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            work()
        else:
            runner(work)

    def _apply_delete_category(self, category: str) -> bool:
        """الباب الوحيد لحذف تصنيف: لا يقول «حُذف» قبل أن يقع، ولا يصمت إن فشل.

        كان يستدعي ``delete_category`` بلا حماية: خطأ في الفهرس وسط الدفعة
        يخرج من هنا إلى سطر لا يقرأه أحد، فيبقى التصنيف في الشريط وقد صارت
        بعض صوره في السلة - أي أن الشاشة تصف حالة لم تعد موجودة، وأسوأ ما فيه
        أن من رأى الصور تختفي لن يعرف أين ذهبت. الآن يُقال ما وقع فعلاً: ما
        نُقل إلى السلة، وما تعذّر ولماذا.
        """
        try:
            line = self._delete_category_now(category)
        except Exception as exc:
            self._refresh_sidebar()
            self.show_library(restore=False)
            self._error(failure_text("حذف التصنيف", exc))
            return False
        self._toast(line)
        return True

    def _delete_category_now(self, category: str) -> str:
        """يحذف التصنيف ويعيد سطر النتيجة: العدد والمصير، بصيغة واحدة."""
        report = self.library.delete_category(category)
        if self.active_category == category or (self.active_category or "").startswith(
            category + "/"
        ):
            self.active_category = None
        self._refresh_sidebar()
        self.show_library(restore=False)
        line = f"نُقلت {photo_count(report.trashed)} إلى السلة، وتُسترجع من «السلة» في الشريط الجانبي"
        if report.failed:
            # الاسم والسبب: «تعذّرت صورة واحدة» تترك صاحب التصنيف يفتح صوره
            # واحدة واحدة ليعرف أيّها، والتقرير يعرف اسمها أصلاً.
            line += (
                f"، و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                f" {_failed_name(report)} — {report.failure}"
            )
        line += self._gone_note(getattr(report, "gone", None) or [])
        return line

    def _move_selection_to(self, target: str) -> str:
        """ينقل المحدد ويعيد سطر نتيجة واحداً: كم نُقل، وكم تعذّر ولماذا.

        والغائب يُفصل قبل النقل ويُقال بجملة التخطّي، كما في التدوير والتصدير
        والحذف والقص: «تعذّرت صورة: اختفى الملف أو المجلد» توحي بمحاولة وقعت
        على ملف، والنقل لا يحتاج الملف أصلاً — الغائب لا يُنقل ولا يُعدّ فاشلاً.
        """
        entries = [entry for entry in self.selected.values() if entry.status == "ok"]
        entries, gone = self._split_present(entries)
        self._exit_select_mode()
        if not entries:
            # لا شيء في مكانه: تُقال الجملة بلون الخطأ ولا يُعلن نقل.
            self._error(gone_batch_text("النقل", gone))
            return ""
        renamed: list[tuple[str, str]] = []

        def move_one(item: Entry) -> Entry:
            # اسم الملف قد يتغيّر عند التصادم، والاسم المعروض لا: يُجمع
            # ليُقال، وإلا صار في التصنيف ملف باسم لا يعرفه المستخدم. ويُقارن
            # الاسم لا المسار: المسار يتغيّر في كل نقل.
            before = item.rel_path
            moved_entry = self.library.move_to_category(item, target)
            if Path(moved_entry.rel_path).name != Path(before).name:
                renamed.append((Path(before).name, Path(moved_entry.rel_path).name))
            return moved_entry

        run = run_batch(entries, move_one)
        moved = run.done
        failures = [(failure.item.name, failure.reason) for failure in run.failures]
        self.show_library(restore=False)
        line = f"نُقلت {photo_count(moved)} إلى «{target or 'الجذر'}»"
        if renamed:
            # الاسمان: الاسم المشغول والاسم الذي أُخذ بدلاً منه.
            was, became = renamed[0]
            line += (
                f"، منها {photo_count(len(renamed))} باسم آخر لأن الاسم كان"
                f" مشغولاً بملف آخر، أوّلها {isolate_ltr(became)} بدل"
                f" {isolate_ltr(was)}"
            )
        if failures:
            line += f"، وتعذّرت {photo_count(len(failures))}: {failures[0][0]} — {failures[0][1]}"
        line += self._gone_note(gone)
        return line

    def _batch_date_dialog(self, _event=None) -> None:
        """يصحّح تاريخ المحدَّد: من أسمائه، أو من بيانات صوره، أو من وقت
        ملفاته، أو بتاريخ واحد كتبه صاحبها.

        والتأكيد يحمل العدد الذي يغطيه الفعل، والنتيجة تحمل العدد الذي تغيّر
        فعلاً - فـ«صُحّح المحدَّد» و«صُحّح 412 من 400» جملتان مختلفتان،
        وواحدة منهما فقط قابلة للتحقق.
        """
        entries = [entry for entry in self.selected.values() if entry.status == "ok"]
        if not entries:
            self._toast("لا صور محددة")
            return
        # المصادر الأربعة كلها حقيقية: الاسم، وبيانات الصورة، ووقت الملف،
        # ويده. وكل مصدر يمرّر نفسه مع التاريخ، فلا يُنسب تاريخ إلى غيره.
        sources = ft.RadioGroup(
            value="name",
            content=ft.Column(
                [
                    ft.Radio(value="name", label="من اسم الملف"),
                    ft.Radio(value="exif", label="من بيانات الصورة"),
                    ft.Radio(value="mtime", label="من وقت الملف"),
                    ft.Radio(value="typed", label="تاريخ أكتبه للمحدَّد كله"),
                ],
                tight=True,
                spacing=0,
            ),
        )
        field = ft.TextField(
            label="التاريخ المكتوب",
            hint_text="2026-05-01 أو 2026-05-01 10:10",
            border=self._input_border(),
            disabled=True,
        )

        def on_source_change(_event) -> None:
            field.disabled = sources.value != "typed"
            with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
                field.update()

        sources.on_change = on_source_change

        def save(_event) -> None:
            choice = sources.value or "name"
            self.close_dialog()
            try:
                if choice == "name":
                    report = self.library.correct_dates(entries, from_name=True)
                elif choice in ("exif", "mtime"):
                    report = self.library.correct_dates(entries, source=choice)
                else:
                    parts = parse_date_input(field.value or "")
                    if parts is None:
                        self._error("اكتب التاريخ على شكل 2026-05-01 أو 2026-05-01 10:10")
                        return
                    report = self.library.correct_dates(
                        entries, date=parts[0], time_known=parts[1]
                    )
            except (OSError, ValueError, sqlite3.Error) as exc:
                # الحوار أُغلق قبل النداء، فبلا كلمة هنا لا يبقى أثر أصلاً. والتحديد
                # يبقى قائماً ليُعاد بعد زوال السبب، والقائمة تُحدَّث لأن ما صُحّح
                # قبل الخطأ وقع فعلاً.
                self._refresh_list()
                self._error(failure_text("تصحيح التاريخ", exc))
                return
            self._exit_select_mode()
            self._refresh_list()
            self._toast(
                self._date_report_line(
                    report,
                    {"name": "اسمها", "exif": "بياناتها", "mtime": "وقت ملفها"}.get(
                        choice, "اسمها"
                    ),
                )
            )

        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("تصحيح تاريخ المحدَّد"),
                content=ft.Column(
                    [
                        ft.Text(
                            f"سيُصحَّح تاريخ {photo_count(len(entries))} من المحدَّد.",
                            size=12,
                        ),
                        sources,
                        field,
                        ft.Text(
                            "ما لا تاريخ له في المصدر المختار يُترك كما هو، ويُقال عدده في النتيجة.",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    tight=True,
                    spacing=10,
                ),
                actions=[
                    ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                    ft.FilledButton("صحّح", on_click=save),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _date_report_line(self, report, skipped_in: str = "اسمها") -> str:
        """سطر واحد يقول ما تغيّر فعلاً، وما بقي، وما تعذّر - لا ما كان مرشَّحاً.

        وثلاثة أشياء تُقال هنا كما تُقاس:
        - حين لا يتغيّر شيء لا يُقال «صُحّح تاريخ لا صور»: رأسٌ يقول فعلاً عن
          صفر، وأول ما يقرأه القارئ.
        - والملف الغائب يُسمّى بغيابه، لا «بلا تاريخ في بياناته»: الثانية
          تبعثه يفتح صورة ليست على القرص.
        - والفاشل يُسمّى باسم ملفه، لا بتفريغ ``Entry`` كاملاً.
        """
        if report.changed:
            line = (
                f"صُحّح تاريخ {photo_count(report.changed, accusative=True)}"
                f" من {photo_count(report.planned, accusative=True)}"
            )
        else:
            line = (
                "لم يتغيّر تاريخ صورة"
                f" من {photo_count(report.planned, accusative=True)}"
            )
        if report.unchanged:
            line += f"، وبقيت {photo_count(report.unchanged)} على تاريخها"
        if report.skipped:
            line += f"، و{photo_count(report.skipped)} بلا تاريخ في {skipped_in}"
        if getattr(report, "gone", None):
            line += self._gone_note(report.gone)
        if report.failed:
            line += (
                f"، و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                f" {report.failure_name} — {report.failure}"
            )
        return line

    def _batch_move_to_category(self, _event=None) -> None:
        """نقل المحدد كعملية واحدة: سطر نتيجة واحد يقول كم نُقل وكم تعذّر.

        لا يتوقف عند أول فشل: صورة واحدة لا تُنقل لا تُسقط البقية، والنهاية
        تقول العدد والاسم والسبب الأول، فلا يبقى المستخدم يخمّن ما جرى.
        """
        entries = [entry for entry in self.selected.values() if entry.status == "ok"]
        if not entries:
            self._toast("لا صور محددة")
            return
        try:
            known = self.library.categories()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار النقل", exc))
            return
        categories = [""] + [value for value in known if value]
        dropdown = ft.Dropdown(
            label="التصنيف الجديد",
            options=[
                ft.DropdownOption(key=value, text=value or "بدون تصنيف (الجذر)")
                for value in categories
            ],
            border=self._input_border(),
        )

        def save(_event) -> None:
            target = dropdown.value or ""
            self.close_dialog()
            line = self._move_selection_to(target)
            # سطر فارغ يعني أن الجملة قيلت بلون الخطأ هناك (لا شيء في مكانه).
            if line:
                self._toast(line)

        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("نقل إلى تصنيف"),
                content=ft.Column(
                    [
                        dropdown,
                        ft.Text(
                            f"سيُنقل {photo_count(len(entries))} من التحديد الحالي.",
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
        )

    def _batch_delete(self, _event) -> None:
        entries = self._batch_entries()
        if not entries:
            return
        hidden = self._hidden_in_selection()

        def confirm(_event) -> None:
            self.close_dialog()
            self._exit_select_mode()
            present, gone = self._split_present(entries)
            if not present:
                self._error(gone_batch_text("النقل إلى السلة", gone))
                return
            bar, count, name, stop = self._batch_progress_dialog("حذف المحدد", len(present))
            progress = self._batch_progress(bar, count, name, stop)

            def finish(report) -> None:
                self.close_progress_dialog()
                self._refresh_list()
                if not report.done:
                    if report.failure:
                        # كما في التدوير: جملة مبنيّة هنا، وسطرها يُكتب هنا.
                        failure_log.record("حذف الصور", None, report.failure_name, report.failure)
                        self._error(f"تعذّر حذف {_failed_name(report)}: {report.failure}")
                    elif report.cancelled:
                        self._toast(
                            stopped_before_any("الحذف", "لم تُنقل صورة إلى السلة")
                        )
                    return
                if report.cancelled:
                    message = (
                        f"أُوقف الحذف بعد {photo_count(report.trashed, accusative=True)}"
                        f" من {photo_count(report.planned, accusative=True)}"
                    )
                elif report.failed:
                    message = (
                        f"نُقلت {photo_count(report.trashed)} إلى السلة،"
                        f" و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                        f" {_failed_name(report)} — {report.failure}"
                    )
                else:
                    message = f"نُقلت {photo_count(report.trashed)} إلى السلة"
                message += self._gone_note(gone)
                # التراجع يستعيد ما نُقل فعلاً، لا كل ما كان محدداً.
                self._toast_undo(message, lambda: self._undo_batch_trash(report.done))

            def work() -> None:
                try:
                    report = self.library.trash_entries(
                        present, progress=progress, should_stop=stop.is_set
                    )
                except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار مفتوحاً
                    message = failure_text("حذف الصور", exc)
                    self.on_ui_thread(lambda: self._abort_progress(message))
                    return
                self.on_ui_thread(lambda: finish(report))

            runner = getattr(self.page, "run_thread", None)
            if runner is None:  # صفحة اختبار بلا خيوط
                work()
            else:
                runner(work)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("حذف الصور"),
            content=ft.Text(
                f"هل تريد حذف {photo_count(len(entries), accusative=True)}؟ ستُنقل إلى سلة البرنامج "
                "ويمكن استرجاعها من الشريط الجانبي."
                + (
                    f" منها {photo_count(hidden)} خارج ما تراه الآن، وستعود وحدها إن تراجعت."
                    if hidden
                    else ""
                )
            ),
            actions=[
                ft.TextButton("إلغاء", on_click=lambda _event: self.close_dialog()),
                ft.FilledButton(
                    "حذف",
                    on_click=confirm,
                    style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.open_dialog(dialog)

    def _undo_batch_trash(self, entries: list[Entry]) -> None:
        """يرجع ما نُقل، ويقول ما لم يرجع ولماذا.

        كان يبتلع كل خطأ: تُضغط «تراجع» فتعود صورتان وتبقى الثالثة في السلة
        بلا كلمة. التراجع الصامت أسوأ من رسالة فشل، لأن المستخدم يظن أن كل شيء
        عاد.
        """
        renamed: list[str] = []

        def restore_one(item: Entry) -> Entry:
            # الاسم على القرص قد يتغيّر إن كان مشغولاً؛ يُجمع ليُقال في نهاية
            # الدفعة، لأن رسالة تقول «استُعيدت» بلا اسم تجعل ملفاً باسم آخر
            # يظهر بلا تفسير.
            before = self.library.data_rel_path(item.rel_path)
            restored = self.library.restore_from_trash(item)
            if restored.rel_path != before:
                renamed.append(Path(restored.rel_path).name)
            return restored

        run = run_batch(entries, restore_one)
        restored = run.done
        failures = [f"«{failure.item.name}»: {failure.reason}" for failure in run.failures]
        self._refresh_list()
        if not failures:
            said = f"{photo_verb('استُعيد')} {photo_count(restored)}"
            if renamed:
                said += (
                    f"، منها {photo_count(len(renamed))} باسم آخر لأن الاسم كان"
                    f" مشغولاً، أوّلها {isolate_ltr(renamed[0])}"
                )
            self._toast(said)
            return
        shown = "؛ ".join(failures[:3])
        if len(failures) > 3:
            shown += f"؛ و{photo_count(len(failures) - 3)} غيرها"
        self._error(
            f"{photo_verb('استُعيد')} {photo_count(restored)}،"
            f" و{photo_verb('تعذّر')} {photo_count(len(failures))}: {shown}"
            " — أعد المحاولة من السلة"
        )

    def _footer(self) -> ft.Control:
        remaining = max(0, self._total - self._loaded)
        # الأرقام لاتينية في كل عدّ (قاعدة المشروع)، والعزل يمنع أن يقلب
        # سياق الجملة العربية ترتيبها.
        text = isolate_rtl(f"عرض {self._loaded} من {self._total}")
        controls: list[ft.Control] = [
            ft.Text(text, size=11, color=MUTED),
            ft.Container(expand=True),
        ]
        if remaining:
            controls.append(
                ft.TextButton(
                    f"عرض المزيد ({min(PAGE_SIZE, remaining)})",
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
        """يحمّل الصفحة التالية عند الاقتراب من آخر الشبكة، ويتذكّر الموضع."""
        pixels = getattr(event, "pixels", 0) or 0
        self._scroll_offset = pixels
        if self._loaded >= self._total:
            return
        max_extent = getattr(event, "max_scroll_extent", 0) or 0
        if max_extent and max_extent - pixels <= 600:
            self._append_page(update=True)

    def _restore_scroll(self) -> None:
        """يعيد الشبكة إلى موضع التمرير الذي غادره المستخدم.

        الرقم هو آخر ما أبلغ عنه العميل في on_scroll (pixels)، أي آخر موضع رُسم
        فعلاً، لا موضعاً نحسبه من عدد البطاقات. و``scroll_interval=120`` يعني أن
        الإبلاغ يُجمَّع كل 120ms، فالموضع قد يتأخر عن آخر بكسل رآه بمقدار تمريرة
        سريعة واحدة.

        و``scroll_to`` في هذه النسخة من Flet دالة غير متزامنة: نداؤها بلا
        انتظار يبني كائن coroutine ويُسقطه، فلا يتحرك شيء — وقد قِيس ذلك
        بالتحذير الذي يرفعه المترجم: «coroutine 'ScrollableControl.scroll_to'
        was never awaited». أي أن العودة من التفاصيل كانت تهبط في أول الشبكة
        دائماً، وكل ما حُمّل قبلها يضيع. الأمر يُسلَّم إلى ``run_task`` الذي
        يملك الحلقة، ولا يُنتظر هنا: إعادة الرسم لا تنتظر التمرير.
        """
        offset = getattr(self, "_scroll_offset", 0.0)
        if not offset:
            return
        runner = getattr(self.page, "run_task", None)
        if runner is None:  # pragma: no cover - صفحة بلا حلقة أحداث
            return
        with contextlib.suppress(Exception):  # pragma: no cover - صفحة أُغلقت
            runner(self.grid.scroll_to, offset=offset)

    def _empty_state(self) -> ft.Control:
        """يقول سبب الفراغ الحقيقي، لا أشهر سبب.

        كان الفرع الأخير يقول «جرّب كلمة بحث أخرى أو امسح خانة البحث» وخانة
        البحث فارغة أصلاً: يُقال ذلك حين يخفي «إخفاء المكرر» ما تبقّى، فيظن
        المستخدم أن صوره ضاعت أو أن البحث علِق.
        """
        matched = self.library.count_matching(self.active_category, self.query)
        clear_search = False
        if self.query.strip():
            title = "لا توجد نتائج مطابقة"
            subtitle = "جرّب كلمة بحث أخرى أو امسح خانة البحث."
            if self.library.search_index_pending():
                # صفرٌ واثق قبل جهوز الفهرس: يُقال إن البحث الآن بالأسماء
                # والمسارات، فربما يجدها بعد لحظات.
                subtitle += (
                    " والبحث الآن في الأسماء والمسارات وحدها حتى يجهز فهرس "
                    "البحث، فقد يجدها بعد قليل."
                )
            show_add = False
            clear_search = True
        elif matched and self.hide_duplicates:
            title = "كل ما هنا مسجّل كمكرر"
            subtitle = (
                "«إخفاء المكرر» يخفيها الآن، فلم يبقَ ما يُعرض. أطفئه لتراها،"
                " أو راجع التكرار من الشريط الجانبي."
            )
            show_add = False
        elif matched and self.no_thumb_only:
            # المفتاح نفسه هو ما أخفى الصور: نسبتها إلى التصنيف تجعل المستخدم
            # يبحث عن سبب غير موجود، و«الكل» مختار بالفعل.
            title = "كل ما هنا له مصغرة"
            subtitle = "«بلا مصغرة (لا صور)» يخفيها الآن، فلم يبقَ ما يُعرض. أطفئه لتراها."
            show_add = False
        elif not matched and self.active_category is not None:
            title = "لا توجد صور في هذا التصنيف"
            subtitle = "أضف صورة إلى هذا التصنيف أو اختر تصنيفاً آخر."
            show_add = True
        elif not self.library.count() and getattr(self, "scanning", False):
            # فهرس فارغ والفحص جارٍ: «لا توجد صور بعد» كذب يدفع إلى الإضافة
            title = "جاري فحص المجلد"
            subtitle = "تُقرأ الصور الآن، وتظهر هنا فور الانتهاء. لا حاجة لفعل شيء."
            show_add = False
        elif not self.library.count():
            title = "لا توجد صور بعد"
            subtitle = "أضف أول صورة إلى مكتبتك، وستظهر هنا."
            show_add = True
        else:
            # لا سبب معروف لهذه الحالة: تُقال كما هي بدل نسبة سبب خاطئ إليها
            title = "لا شيء لعرضه في هذا العرض"
            subtitle = "اختر «الكل» من الشريط الجانبي، أو أعد التحميل من الإعدادات."
            show_add = False

        children: list[ft.Control] = [
            ft.Icon(ft.Icons.PHOTO_LIBRARY_OUTLINED, size=56, color="#CBD5E1"),
            ft.Text(title, size=18, weight=ft.FontWeight.BOLD, color=TEXT),
            ft.Text(subtitle, size=13, color=MUTED),
        ]
        if clear_search:
            # المخرج المكتوب كان يستلزم تحديد النص وحذفه: زر يفعله بنقرة
            children.append(
                ft.TextButton(
                    "امسح البحث",
                    icon=ft.Icons.CLOSE,
                    on_click=lambda _event: self._clear_search(),
                )
            )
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

    def _card(
        self,
        entry: Entry,
        *,
        justified: bool = False,
        size: tuple[float, float] | None = None,
    ) -> ft.Control:
        # البطاقة تعرض مصغرة صغيرة مخصّصة لها، لا الأصل الكامل: شبكة من 120
        # بطاقة كانت تفكّ ترميز 120 صورة كاملة.
        fit = None if self._thumb_fit() == THUMB_FIT_COVER else self.library.fit_thumbnail(entry)
        source = str(fit) if fit is not None else picture_source(entry)
        failure = getattr(self, "_thumb_failures", {}).get(entry.rel_path)
        # الصورة تُعرض دائماً. صورة تعذّرت مصغرتها صورة سليمة: علامة صورة
        # تالفة فوقها تقول عنها ما ليس فيها، والكلمة وحدها تحمل الخبر.
        mode = self._thumb_fit()
        if mode == THUMB_FIT_BLUR:
            # الصورة كاملة داخل البطاقة، وحولها نسخة منها مموّهة ومعتّمة تملأ
            # الفراغ: لا يُقتطع شيء، والبطاقة تبقى بحجم بقية البطاقات.
            background = ft.Container(
                expand=True,
                blur=ft.Blur(18, 18),
                image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
            )
            picture = ft.Container(
                expand=True,
                image=ft.DecorationImage(src=source, fit=ft.BoxFit.CONTAIN),
            )
            stack = ft.Stack(
                [
                    background,
                    ft.Container(expand=True, bgcolor="#0F172A", opacity=0.35),
                    picture,
                ],
                expand=True,
            )
            base_media: ft.Control = stack
            slot_media: object = _BlurMedia(stack, background, picture)
        else:
            base_media = ft.Container(
                # المصغرة تتمدد، والشرح يحتفظ بارتفاعه: البطاقة تملأ خليتها
                # مهما كان مقاس النافذة، ولا يُقص نصها.
                expand=True,
                image=ft.DecorationImage(src=source, fit=ft.BoxFit.COVER),
            )
            slot_media = base_media
        # الإطار قد يكون حاوية أو وسيط الوضع الكامل، وكلاهما يُقاس بنفس الواجهة
        media: Any = base_media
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
        if not file_is_there(entry):
            # الملف نفسه ليس في مكانه: البطاقة تبقى (الفهرس يحتفظ باسمها
            # وتاريخها وقصّها) لكن الصورة المعروضة ليست ما في القرص الآن،
            # ومن يضغطها كان يكتشف ذلك بعد الفتح. الشارة تقولها قبل الضغط.
            badge = ft.Container(
                right=8,
                bottom=8,
                bgcolor="#7F1D1D",
                border_radius=8,
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                tooltip="الملف ليس في مكانه. الفهرس ما زال يحتفظ باسمها وتاريخها وقصّها",
                content=ft.Text("ملفها غائب", size=10, color="#FFFFFF"),
            )
        elif failure is not None:
            # صورة تعذّرت مصغرتها صورة سليمة: تُعرض الصورة، وتقول الشارة ما
            # حدث بالكلمة. علامة صورة تالفة فوق صورة جيدة تقول عنها ما ليس
            # فيها، والسبب يبقى في التلميح حتى لا يبقى الفشل بلا تفسير.
            badge = ft.Container(
                right=8,
                bottom=8,
                bgcolor="#FEE2E2",
                border_radius=8,
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                tooltip=failure,
                content=ft.Text("المصغرة تعذّرت", size=10, color="#991B1B"),
            )
        elif entry.thumb_path is None or not entry.thumb_path.exists():
            # الصف في القائمة لأن المصغرة غائبة عن القرص، سواء عرضت البطاقة
            # بطاقةً أُعيد بناؤها أو الأصل. سبب الوجود في القائمة يُقال، لا
            # يُستنتج من الصورة المعروضة.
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
        if justified:
            # البطاقة هنا هي الصورة، فشرح سفلي بارتفاع 62 كان يقصّ منها بقدره:
            # التاريخ شريط رقيق فوق الصورة، والاسم يبقى في شاشة التفاصيل.
            overlays.append(
                ft.Container(
                    left=0,
                    right=0,
                    bottom=0,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                    bgcolor="#0F172AB8",
                    content=ft.Text(
                        card_date(entry)[0],
                        size=11,
                        color="#FFFFFF",
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=card_date(entry)[1],
                    ),
                )
            )
        if badge is not None:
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
        self._card_slots[entry.rel_path] = (entry, slot_media, badge)
        card = entry.card_path
        if card is None or not card.exists():
            # بطاقة بلا ملف: العامل يعيد صنعها، وإلا بقيت صورة بلا صورة.
            self.thumbs.request(entry)
        elif fit is None and self._thumb_fit() != THUMB_FIT_COVER:
            # الوضع يحتاج المصغرة الكاملة ولم تُصنع بعد: العامل يصنعها في
            # الخلفية، وتصل البطاقة بصورتها المربعة حتى تجهز.
            self.thumbs.request(entry)

        if justified:
            # الصف يحدّد مقاس البطاقة، والمساحة تُقاس صراحةً: Stack بلا مقاس
            # داخل حاوية بلا مقاس لا يرسم صورته، فتظهر البطاقة بيضاء.
            width, height = size if size is not None else (None, None)
            media.expand = False
            media.width = width
            media.height = height
            return self._focusable_card(
                entry,
                ft.Container(
                    width=width,
                    height=height,
                    bgcolor=CARD,
                    border_radius=12,
                    clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                    border=ft.Border.all(1, BORDER),
                    content=media,
                ),
            )

        return self._focusable_card(
            entry,
            ft.Container(
                bgcolor=CARD,
                border_radius=16,
                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                border=ft.Border.all(1, BORDER),
                shadow=ft.BoxShadow(
                    blur_radius=10,
                    color="#0F172A14",
                    offset=ft.Offset(0, 3),
                ),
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
                                        card_date(entry)[0],
                                        size=11,
                                        color=MUTED,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        tooltip=card_date(entry)[1],
                                    ),
                                ],
                                spacing=2,
                                tight=True,
                            ),
                        ),
                    ],
                    spacing=0,
                ),
            ),
        )

    def _focusable_card(self, entry: Entry, card: ft.Container) -> ft.Control:
        """البطاقة زرّ: Container لا يحمل عقدة تركيز، فكان Tab يتجاوز الشبكة.

        الزر (TextButton) يحمل التركيز ويُنشّطه Space وEnter، وحلقة التركيز
        إطار سميك على البطاقة نفسها لا لون تحويم، فلا يُخلط بينهما.
        """
        resting = card.border

        def activate() -> None:
            self._on_card_click(entry)

        action = activate

        def ring(on: bool) -> None:
            self._focus_action = (
                action if on else (None if self._focus_action is action else self._focus_action)
            )

            def draw() -> None:
                card.border = ft.Border.all(2, PRIMARY) if on else resting
                with contextlib.suppress(Exception):
                    card.update()

            self.on_ui_thread(draw)

        return ft.TextButton(
            content=card,
            # هوية البطاقة على الزر: أي مسار تحمله معروف من الزر نفسه، لا من
            # ترتيب الشبكة ولا من قبضة قد تُبنى من جديد.
            data=entry.rel_path,
            # المقاس يبقى على الزر أيضاً: الصف المبرَّر يقيس بطاقاته، والزر هو
            # ما يُبنى في الشبكة الآن.
            width=card.width,
            height=card.height,
            on_click=lambda _event, item=entry: self._on_card_click(item),
            on_focus=lambda _event: ring(True),
            on_blur=lambda _event: ring(False),
            style=ft.ButtonStyle(
                padding=ft.Padding.all(0),
                bgcolor=ft.Colors.TRANSPARENT,
                overlay_color=ft.Colors.TRANSPARENT,
                shape=ft.RoundedRectangleBorder(radius=16),
            ),
        )

    def _entry_for_thumb(self, rel_path: str) -> Entry | None:
        slot = self._card_slots.get(rel_path)
        if slot is not None:
            return slot[0]
        return self.library.entries.get(rel_path)

    def _on_thumb_ready(self, entry: Entry) -> None:
        """يستبدل صورة البطاقة حين تصبح مصغرتها جاهزة، من خيط العامل."""
        self._queue_alerts_refresh()
        slot = self._card_slots.get(entry.rel_path)
        if slot is None:
            return
        _, media, badge = slot
        source = entry.card_path or entry.thumb_path
        if self._thumb_fit() != THUMB_FIT_COVER:
            fit = self.library.fit_thumbnail(entry)
            if fit is not None:
                source = fit
        if source is None:
            return
        try:
            if isinstance(media, _BlurMedia):
                media.set_source(str(source))
            else:
                media.image = ft.DecorationImage(src=str(source), fit=ft.BoxFit.COVER)
            media.update()
            if badge is not None:
                badge.visible = False
                badge.update()
        except Exception:  # pragma: no cover - نافذة أُغلقت: الرسم فيها لا يُبلَّغ عنه
            pass

    def _queue_alerts_refresh(self) -> None:
        """يحدّث شريط التحذيرات من خيط العامل، مرة كل ثانيتين على الأكثر.

        الشريط يقول "بقي N صورة" و"تعذّر M"، وكلاهما يتغيّر مع كل دفعة
        مصغرات. بلا هذا يبقى الشريط على أرقام أول رسم، فيقول "بقي 8000"
        بعد أن تنتهي المكتبة.
        """
        with self._alert_lock:
            now = time.monotonic()
            elapsed = now - self._alert_last
            if elapsed >= ALERT_REFRESH_SECONDS:
                self._alert_last = now
                self._alert_pending = False
                refresh_now = True
            else:
                refresh_now = False
                if not self._alert_pending:
                    self._alert_pending = True
                    timer = threading.Timer(
                        ALERT_REFRESH_SECONDS - elapsed, self._refresh_alerts_later
                    )
                    timer.daemon = True
                    timer.start()
        if refresh_now:
            self._refresh_alerts()

    def _refresh_alerts_later(self) -> None:
        """آخر تحديث في الدفعة: يعيد الرقم النهائي بعد انتهاء التهدئة."""
        with self._alert_lock:
            self._alert_pending = False
            self._alert_last = time.monotonic()
        self._refresh_alerts()

    def _refresh_alerts(self) -> None:
        """يعيد بناء شريط التحذيرات وحده، بلا إعادة رسم الشبكة.

        يُنفَّذ على خيط الواجهة: تغيير قائمة عناصر من خيط العامل قد يُرسل
        رقعة لا تصل، فتظل الشاشة على نصها القديم.
        """
        with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
            self.page.run_thread(self._rebuild_alerts)

    def _rebuild_alerts(self) -> None:
        """يُنادى من خيط: بناء التحذيرات وكتابتها على الشاشة يجريان على حلقة الأحداث."""

        def draw() -> None:
            area = getattr(self, "_alerts_area", None)
            if area is None:
                return
            try:
                area.controls = self._build_alerts()
                area.visible = bool(area.controls)
                host = getattr(self, "_alerts_host", None)
                if host is not None:
                    host.height = self._alerts_strip_height(area.controls)
                    host.visible = area.visible
                    host.update()
                area.update()
            except Exception:  # pragma: no cover - نافذة أُغلقت: الرسم فيها لا يُبلَّغ عنه
                pass

        self.on_ui_thread(draw)

    def _on_thumb_failed(self, rel_path: str, raw: str, error: BaseException | None) -> None:
        """يعلّم بطاقة الصورة أن مصغرتها تعذّرت، من خيط العامل، بسببها.

        النصّ الخام يبقى في ``_thumb_failures`` لأنه ما في السجل، والشريط
        يقرأ السبب منه بنفس المطابقة بعد إعادة التشغيل؛ والتلميح الذي يراه
        صاحب المكتبة يُصاغ عربياً باسم الصورة، فلا يصل نصّ نظام إنجليزي إلى
        الشاشة في اللحظة التي تعذّر فيها شيء.
        """
        failures = getattr(self, "_thumb_failures", None)
        if failures is None:
            return
        failures[rel_path] = raw
        # اسم الملف لا الاسم المعروض: التلميح يجب أن يدلّ على الملف الذي فشل،
        # وهذا ما يبحث عنه صاحبه على القرص وفي السجل.
        shown = (
            failure_text("تجهيز المصغرة", error, Path(rel_path).name) if error is not None else raw
        )
        self._queue_alerts_refresh()
        slot = self._card_slots.get(rel_path)
        if slot is None:
            return
        _, media, badge = slot
        try:
            # الإطار نفسه يتحوّل إلى علامة صورة تالفة، فلا يبقى مستطيل أبيض
            media.image = None
            media.bgcolor = "#F1F5F9"
            media.alignment = ft.Alignment.CENTER
            media.content = ft.Icon(ft.Icons.BROKEN_IMAGE_OUTLINED, size=30, color="#94A3B8")
            media.update()
        except Exception:  # pragma: no cover - نافذة أُغلقت: الرسم فيها لا يُبلَّغ عنه
            pass
        if badge is None:
            return
        try:
            badge.bgcolor = "#FEE2E2"
            badge.tooltip = shown
            row = badge.content
            if isinstance(row, ft.Row):
                for control in row.controls:
                    if isinstance(control, ft.Text):
                        control.value = "المصغرة تعذّرت"
                        control.color = "#991B1B"
                    elif isinstance(control, ft.Icon):
                        control.icon = ft.Icons.BROKEN_IMAGE_OUTLINED
                        control.color = "#991B1B"
            badge.update()
        except Exception:  # pragma: no cover - نافذة أُغلقت: الرسم فيها لا يُبلَّغ عنه
            pass

    def _retry_failed_thumbs(self) -> None:
        """يعيد فحص الصور التي تعذّرت مصغرتها، ويقول كم صورة أُعيد فحصها."""
        cleared = self.thumbs.retry_failed()
        self._thumb_failures = {}
        self.show_library()
        self._toast(f"أُعيد فحص {photo_count(cleared)} تعذّرت مصغرتها")

    def _on_refresh(self, _event) -> None:
        """تحديث المكتبة في خيط، مع تقدّم وإيقاف.

        كان الفحص يمشي على خيط الرسم: زر التحديث مع مئة ألف صورة يعني نافذة
        متجمدة بلا كلمة. وهو الزر الذي يُضغط أكثر من غيره.
        """
        self._scan_in_thread(self._finish_refresh)

    def _rebuild_index_here(self) -> None:
        """يبني فهرساً جديداً فوق الصور نفسها، حين يكون الفهرس غير قابل للكتابة.

        الطريق الأول للخروج من وضع القراءة فقط. يعمل في خيط لأن الفحص الذي
        يليه يمسح القرص، ولا يُقال «تمّ» قبل أن يقع.
        """
        status = ft.Text("جارٍ بناء فهرس جديد وقراءة الصور…", size=12, color=MUTED)
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("فهرس جديد"),
                content=status,
                actions=[],
            )
        )

        def work() -> None:
            try:
                built = self.library.rebuild_index_here()
            except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يُبتلع
                message = failure_text("بناء فهرس جديد", exc)
                self.on_ui_thread(lambda: self._rebuild_index_done(None, message))
                return
            self.on_ui_thread(lambda: self._rebuild_index_done(built, ""))

        threading.Thread(target=work, daemon=True).start()

    def _rebuild_index_done(self, built: int | None, error: str) -> None:
        self.close_dialog()
        if built is None:
            self._toast(error or "تعذّر بناء فهرس جديد.")
            return
        self._toast(f"بُني فهرس جديد من {photo_count(built, accusative=True)}")
        self.show_library()

    async def _copy_library_to_folder(self, _event) -> None:
        """ينسخ المكتبة إلى مجلد يختاره صاحبها، فيُفتح من هناك للكتابة.

        المنتقي يعطي المجلد؛ وبلا منتقي (بيئة بلا نافذة اختيار) تُقال الحال
        وتبقى الجملة التي تقول كيف يُنسخ باليد، فلا زرّ يبدو معطّلاً بلا سبب.
        """
        try:
            folder = await self.file_picker.get_directory_path(
                dialog_title="اختر مجلداً لنسخ المكتبة إليه"
            )
        except Exception:  # pragma: no cover - يعتمد على البيئة
            self._error(
                "لم تُفتح نافذة اختيار المجلدات: هذه البيئة لا توفّرها. انسخ "
                "مجلد المكتبة بنفسك إلى مجلد يُكتب فيه ثم اختره من الإعدادات."
            )
            return
        if not folder:
            return
        self._start_copy_to(Path(folder))

    def _start_copy_to(self, destination: Path) -> None:
        """النسخ في خيط بحوار تقدّم: آلاف الصور لا تُنسخ على خيط الرسم."""
        bar, count, name, stop = self.progress_dialog("نسخ المكتبة", 0)
        count.value = "جارٍ سرد ملفات المكتبة…"
        name.value = ""
        progress = self.progress_reporter(bar, count, name, stop)

        def work() -> None:
            try:
                report = self.library.copy_to(
                    destination, progress=progress, should_stop=stop.is_set
                )
            except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار
                message = failure_text("نسخ المكتبة", exc)
                self.on_ui_thread(lambda: self._abort_progress(message))
                return
            self.on_ui_thread(lambda: self._copy_done(report))

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            work()
        else:
            runner(work)

    def _copy_done(self, report: dict) -> None:
        """تقرير النسخة في حوار يبقى: أرقام تُقرأ، لا شريط يمرّ."""
        self.close_progress_dialog()
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("نُسخت المكتبة"),
                content=ft.Text(copy_report_text(report), size=12),
                actions=[
                    ft.TextButton(
                        "حسناً", on_click=lambda _event: self.close_dialog()
                    )
                ],
            )
        )

    def _scan_in_thread(self, finish) -> None:
        """فحص واحد في خيط، بحوار تقدّم، وإنهاؤه على خيط الواجهة.

        مكان واحد للفحص لأن له مكانين على الشاشة: زرّ «تحديث» وإعادة فحص
        المجلد المفتوح من حوار المكتبة. الثاني كان يبقى على خيط الرسم بلا حوار
        (قيس 06:49: ``dialogs_open_during_scan=[0]``)، وخطأ الفهرس يخرج منه إلى
        المعالج بلا كلمة.
        """
        bar, count, name, stop = self.progress_dialog("تحديث المكتبة", 0)
        count.value = "جارٍ سرد ملفات Data …"
        name.value = ""

        progress = self.progress_reporter(bar, count, name, stop)

        def work() -> None:
            try:
                added = self.library.scan(should_stop=stop.is_set, progress=progress)
            except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار مفتوحاً
                message = failure_text("تحديث المكتبة", exc)
                self.on_ui_thread(lambda: self._abort_progress(message))
                return
            report = self.library.last_scan
            # الإغلاق والرسالة على خيط الواجهة: من خيط العمل لا تصل إلى الشاشة
            self.on_ui_thread(lambda: finish(added, report))

        runner = getattr(self.page, "run_thread", None)
        if runner is None:  # صفحة اختبار بلا خيوط
            work()
        else:
            runner(work)

    def _finish_library_path_rescan(self, added: int, report) -> None:
        """إعادة فحص المجلد المفتوح: يقول ما جرى، أو يعيد الحوار إن غاب Data.

        السطر هو سطر التحديث نفسه (``_finish_refresh``): إعادة الفحص من
        الإعدادات وتحديث المكتبة فعل واحد، فلا يكون لهما صيغتان.
        """
        self.close_progress_dialog()
        if self.library.data_available:
            self._startup_error = None
            self._failed_root = None
            self._finish_refresh(added, report)
            return
        # ما زال غير متاح: نعيد الحوار ليبقى الطريق مفتوحاً.
        self.show_library()
        self.open_library_dialog()

    def _finish_refresh(self, added: int, report) -> None:
        """يقول ما جرى في التحديث: أين توقّف، أو ما اختفى، أو ما أُضيف."""
        self.close_progress_dialog()
        self.show_library()
        if report is not None and report.cancelled:
            self._toast(
                f"أُوقف الفحص بعد {progress_count(report.checked, report.planned)}،"
                " وما فُحص محفوظ. أعد التحديث لإكمال الباقي"
            )
            return
        said = self._refresh_result(added, report)
        if report is not None and report.trouble:
            # ما اختفى أو تعذّرت قراءته يُضاف إلى السطر ولا يستبدله: كان
            # يُستبدل، فيُقرأ تحذير بلا كم قُرئ ولا كم أُضيف.
            said = f"{said}\n{report.trouble}".strip()
        self._toast(said)

    @staticmethod
    def _refresh_result(added: int, report) -> str:
        """السطر المشترك لكل فحص: قرأ كم، وأضاف كم، وتغيّر كم."""
        return scan_result_sentence(added, report)

    # ------------------------------------------------------------------
    # إضافة صورة
    # ------------------------------------------------------------------

    async def _on_add(self, _event) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="اختر صوراً",
                file_type=ft.FilePickerFileType.IMAGE,
                allow_multiple=True,
            )
        except Exception:  # pragma: no cover - يعتمد على البيئة
            # لا نافذة اختيار هنا: لا نقف عند الرسالة، بل نعطي الطريق الذي
            # يعمل بلا نافذة - كتابة مسار الصورة أو مساراتها.
            self.open_add_by_path_dialog()
            return

        if not files:
            return

        # اختيار متعدد: كل ملف يأخذ ما تعطيه إضافة الصورة الواحدة، بلا نموذج
        # اسم لكل واحد منها. والاختيار المفرد يبقى على النموذج كما كان.
        chosen = [Path(item.path) for item in files if item.path]
        if not chosen:
            # لا ندّعي نسخة أخرى من البرنامج: هذا هو البرنامج، ورسالة تقول
            # «تعمل في نسخة أخرى» تترك القارئ يبحث عن نسخة لا وجود لها.
            self._error("لم يصل مسار الملف، فلم تُضف صورة. جرّب مرة أخرى.")
            return
        self._add_paths(chosen)

    def _add_paths(self, chosen: list[Path]) -> None:
        """يضيف صوراً بمساراتها: واحدة بنموذجها، وأكثر من واحدة دفعة واحدة.

        الوصفة واحدة للمصدرين: نافذة الاختيار، والمسار المكتوب بيد المستخدم.
        """
        if len(chosen) > 1:
            self._start_bulk_add(chosen)
            return
        source = chosen[0]
        existing = self.library.entry_for_path(source)
        if existing is not None:
            # الصورة مسجّلة بالفعل: لا نمرّرها على نموذج الإضافة حتى لا يطمس
            # الاسم الافتراضي اسماً مخصّصاً محفوظاً.
            self.show_detail(existing)
            self._toast("هذه الصورة موجودة بالفعل في المكتبة")
            return
        date = parse_timestamp(source.stem)
        # من أين جاء التاريخ المقترح: الاسم أو وقت الملف. النموذج يمرّره كما
        # هو، والصورة تُسجَّل بمصدرها لا بمصدر الاسم الذي سيكتبه البرنامج.
        date_source = DATE_SOURCE_NAME if date is not None else DATE_SOURCE_MTIME
        if date is None:
            date = datetime.fromtimestamp(source.stat().st_mtime)
        self.show_add_form(source, date, date_source)

    def open_add_by_path_dialog(self) -> None:
        """يفتح حوار الإضافة بمسار، ويقول سبب تعذّره بدل زرّ بلا أثر."""
        try:
            self._open_add_by_path_dialog()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح حوار الإضافة بمسار", exc))

    def _open_add_by_path_dialog(self) -> None:
        """إضافة صور بمساراتها، بلا نافذة اختيار.

        نافذة الاختيار ليست موجودة في كل بيئة، والرسالة وحدها تترك المستخدم
        أمام عمل يدوي: هذه نافذة تكتب فيها المسار أو المسارات، وتضيفها كما
        تضيفها النافذة، بنموذج الصورة الواحدة أو بدفعة.
        """
        # المثال سطر مستقل تحت الحقل لا نصّ داخل الحقل: النصّ داخل الحقل
        # يختفي عند أول حرف، فيبقى صندوق فارغ بلا مثال. وهو معزول LTR وبلا
        # التفاف، فلا ينكسر المسار إلى نصفين ويُقرأ كمسار فيه فاصل سطر.
        example = ft.Text(
            isolate_ltr(path_example()),
            size=11,
            color=MUTED,
            no_wrap=True,
            max_lines=1,
        )
        field = ft.TextField(
            label="مسار الصورة، أو مساراتها سطراً لكل صورة",
            multiline=True,
            min_lines=2,
            max_lines=5,
            autofocus=True,
        )
        note = ft.Text(
            "لم تُفتح نافذة اختيار الصور: هذه البيئة لا توفّر نافذة اختيار. "
            "اكتب مسار الصورة هنا، أو عدة مسارات كل واحد في سطر، هكذا:",
            size=12,
            color=MUTED,
        )
        error = ft.Text("", size=12, color=DANGER)
        self.open_dialog(
            ft.AlertDialog(
                title=ft.Text("إضافة صور بمساراتها"),
                content=ft.Column(
                    [note, field, example, error],
                    tight=True,
                    spacing=8,
                    width=420,
                ),
                actions=[
                    ft.FilledButton(
                        "أضف",
                        icon=ft.Icons.ADD,
                        on_click=lambda _event: self._add_by_path(field, error),
                        style=self._button_style(),
                    ),
                    ft.TextButton("إغلاق", on_click=lambda _event: self.close_dialog()),
                ],
            )
        )

    def _add_by_path(self, field: ft.TextField, error: ft.Text) -> None:
        """يقرأ المسارات المكتوبة، ويضيفها إن وُجدت كلها، وإلا قال أيها غائب."""
        raw = (field.value or "").strip()
        if not raw:
            error.value = "اكتب مسار صورة أولاً"
            self.page.update()
            return
        paths = [
            Path(part.strip().strip('"')).expanduser() for part in raw.splitlines() if part.strip()
        ]
        missing = [path for path in paths if not path.exists()]
        if missing:
            # الرسالة في الحوار نفسه: إغلاقه على مسار خاطئ يمحو ما كُتب.
            error.value = f"لا يوجد ملف بهذا المسار: {missing[0]}"
            self.page.update()
            return
        folders = [path for path in paths if not path.is_file()]
        if folders:
            # مسار موجود لكنه مجلد: «لا يوجد ملف» عنه كذبٌ صغير يُربك من يراه
            # أمامه على القرص. يُقال ما هو، لا ما ليس موجوداً.
            error.value = f"هذا مسار مجلد لا صورة: {folders[0]}"
            self.page.update()
            return
        self.close_dialog()
        self._add_paths(paths)
