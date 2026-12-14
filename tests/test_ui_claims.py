"""كل نصّ عدّ في الواجهة يقول عن أي شيء يتكلّم، ولا يدّعي عن المكتبة ما ليس فيها.

«14 صورة في «الكل»» تُقرأ «في مكتبتي 14 صورة». وهي عدّ لما اختير للعرض: فلتر
مفتوح، أو «بلا مصغرة»، أو بحث. فالنصّ صار «المعروض في «الكل»: 14 صورة». وشارة
التاريخ على البطاقة كانت تعرض تاريخاً بلا علامة، ومن يقرأه يحسبه تاريخ الصورة،
وقد يكون وقت تعديل الملف.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from core import DATE_SOURCE_EXIF, DATE_SOURCE_MTIME, DATE_SOURCE_NAME, Library
from ui.labels import GUESSED_DATE_MARK, card_date


class Entry:
    """أقلّ ما تحتاجه شارة التاريخ: تاريخ ومصدره."""

    def __init__(self, source, known: bool = True) -> None:
        self.date = datetime(2026, 9, 1, 10, 10, 0)
        self.time_known = known
        self.date_source = source


def test_a_guessed_date_is_marked_on_the_card_and_says_why() -> None:
    for source in (None, DATE_SOURCE_MTIME):
        shown, note = card_date(Entry(source))
        assert shown.startswith(GUESSED_DATE_MARK), (source, shown)
        assert "لا من الصورة" in note or "لا يُعرف" in note, note


def test_a_known_date_is_shown_without_the_mark_and_says_where_it_came_from() -> None:
    for source in (DATE_SOURCE_EXIF, DATE_SOURCE_NAME):
        shown, note = card_date(Entry(source))
        assert not shown.startswith(GUESSED_DATE_MARK), (source, shown)
        assert "من" in note, note


def test_the_count_line_says_what_it_counts(tmp_path: Path) -> None:
    """النصّ نفسه: «المعروض في …» لا «N صورة في …»."""
    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=True)

    class CountText:
        value = ""

        def update(self) -> None:
            pass

    screen = object.__new__(LibraryScreen)
    screen.library = library
    screen.count_text = CountText()
    screen.active_category = None
    screen.query = ""
    screen.hide_duplicates = False
    screen.no_thumb_only = False
    screen.guessed_date_only = False
    screen._total = 1
    screen._loaded = 1
    screen._thumb_failures = {}
    screen._missing_count_version = library.write_version
    screen._exclude = []
    try:
        line = LibraryScreen._count_line(screen)
        assert line.startswith("المعروض في"), line
        assert "صورة" in line
        screen.query = "قطة"
        line = LibraryScreen._count_line(screen)
        assert line.startswith("النتائج في"), line
        assert "نتيجة" in line
    finally:
        library.close()


def test_the_library_count_says_what_it_rests_on(tmp_path: Path) -> None:
    """رقم «الكل» من الفهرس: يُقال مصدره، ووقت آخر فحص، أو أنه لم يُفحص."""
    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=False)
    screen = object.__new__(LibraryScreen)
    screen.library = library
    try:
        assert library.last_scan_at() is None
        tip = LibraryScreen._library_count_tooltip(screen, library.summary_counts())
        assert "لم يُفحص" in tip, tip
        assert "الفهرس" in tip, tip

        library.scan()
        scanned = library.last_scan_at()
        assert scanned is not None, "الفحص لم يُسجّل وقته"
        tip = LibraryScreen._library_count_tooltip(screen, library.summary_counts())
        assert "آخر فحص" in tip, tip
        assert "صورة" in tip, tip
    finally:
        library.close()

    # الوقت يبقى بعد إعادة التشغيل: التلميح لا يعتمد على ذاكرة الجلسة.
    reopened = Library(root=tmp_path / "lib", scan_now=False)
    try:
        assert reopened.last_scan_at() is not None
    finally:
        reopened.close()


def test_the_library_count_carries_a_mark_only_when_no_scan_vouches_for_it(
    tmp_path: Path,
) -> None:
    """التلميح لا يُقرأ إلا بيد: الرقم بلا شاهد يحمل علامة على البطاقة."""
    from datetime import datetime, timedelta

    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=False)
    screen = object.__new__(LibraryScreen)
    screen.library = library
    try:
        assert LibraryScreen._library_count_mark(screen) == LibraryScreen.UNWITNESSED_MARK

        library.scan()
        assert LibraryScreen._library_count_mark(screen) is None, "فحص الآن يشهد للرقم"

        old = (datetime.now() - timedelta(hours=LibraryScreen.SCAN_WITNESS_HOURS + 1))
        library._set_meta(library.LAST_SCAN_META, old.isoformat(sep=" ", timespec="seconds"))
        library.conn.commit()
        assert (
            LibraryScreen._library_count_mark(screen) == LibraryScreen.UNWITNESSED_MARK
        ), "فحص قديم لا يشهد"
    finally:
        library.close()


def test_the_tile_itself_carries_the_mark_not_only_the_tooltip(tmp_path: Path) -> None:
    """الوصل: البطاقة تُبنى بالعلامة فعلاً، لا الدالة وحدها."""
    import flet as ft

    from ui.library import LibraryScreen

    screen = object.__new__(LibraryScreen)
    screen.active_category = None
    screen._focus_action = None
    screen.on_ui_thread = lambda work: work()
    screen._select_category = lambda _category: None

    marked = screen._category_tile(
        None, "الكل", 3, ft.Icons.PHOTO_LIBRARY_OUTLINED, tooltip="تلميح", mark="؟"
    )
    plain = screen._category_tile(
        None, "الكل", 3, ft.Icons.PHOTO_LIBRARY_OUTLINED, tooltip="تلميح"
    )

    def texts(control) -> list[str]:
        found: list[str] = []
        value = getattr(control, "value", None)
        if isinstance(value, str):
            found.append(value)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(control, attr, None)
            if child is None:
                continue
            for item in child if isinstance(child, list) else [child]:
                if isinstance(item, str):
                    found.append(item)
                else:
                    found.extend(texts(item))
        return found

    assert "؟" in texts(marked), "العلامة لم تُرسم على البطاقة"
    assert "؟" not in texts(plain), "علامة بلا سبب"


def test_the_thumbnail_warning_claims_only_what_the_app_did(tmp_path: Path) -> None:
    """تحذير المصغرات كان يقول «الصور نفسها سليمة في مكانها» — ادّعاء عن القرص
    لا يُقاس في شريط. والصادق فعلُ البرنامج: لم يحذف صورة."""
    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=True)
    screen = object.__new__(LibraryScreen)
    screen.library = library
    screen._thumb_failures = {"a/2026-09-01_101010.jpg": "OSError: boom"}
    try:
        joined = LibraryScreen._thumb_failure_message(
            screen._thumb_failures, "تعذّرت قراءة الصورة"
        )
        assert "ولم يحذف البرنامج صورة منها" in joined, joined
        assert "سليمة في مكانها" not in joined, joined
    finally:
        library.close()


def test_the_missing_files_alert_says_when_the_disk_was_last_checked(
    tmp_path: Path,
) -> None:
    """«ملفاتها مفقودة» ادّعاء عن القرص من الفهرس: يُقال معه وقت الفحص."""
    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=True)
    source.unlink()
    library.scan()
    assert library.summary_counts()["missing"] == 1

    screen = object.__new__(LibraryScreen)
    screen.library = library
    screen._thumb_failures = {}
    screen._event_notices = []
    screen._events_expanded = False
    screen.no_thumb_only = False
    screen.guessed_date_only = False
    screen.on_ui_thread = lambda work: work()
    try:
        texts = " ".join(
            str(getattr(control, "value", "")) for control in _alert_texts(screen)
        )
        assert "مفقودة" in texts
        assert "آخر فحص للقرص" in texts, texts
    finally:
        library.close()


def _alert_texts(screen) -> list:
    """نصوص التحذيرات كما تُبنى فعلاً، بلا صفحة."""
    import flet as ft

    found: list = []

    def walk(control) -> None:
        value = getattr(control, "value", None)
        if isinstance(value, str):
            found.append(control)
        for attr in ("content", "controls", "actions", "title", "text"):
            child = getattr(control, attr, None)
            if child is None:
                continue
            for item in child if isinstance(child, list) else [child]:
                if not isinstance(item, (str, int, float)) and isinstance(
                    item, ft.Control
                ):
                    walk(item)

    for alert in screen._build_alerts():
        walk(alert)
    return found


def test_the_pending_count_does_not_borrow_from_other_photos(tmp_path: Path) -> None:
    """الطرح الكلي كان يُنقص عدّ صورة ما زالت تنتظر، ويصل إلى ما تحت الصفر.

    قيس على ثلاث صور: فشلت مصغرتان وحُذفتا نهائياً، فصار التحذير «بقي -1 صورة».
    """
    source = tmp_path / "lib" / "Data" / "a"
    source.mkdir(parents=True, exist_ok=True)
    for index in (1, 2, 3):
        Image.new("RGB", (60, 40), (10, 20, 30)).save(source / f"p{index}.jpg")
    library = Library(root=tmp_path / "lib", scan_now=True)
    try:
        for name in ("a/p1.jpg", "a/p2.jpg"):
            library.record_thumb_failure(name, "OSError: boom")
        for name in ("a/p1.jpg", "a/p2.jpg"):
            library.purge(library.entries[name])
        counts = library.summary_counts()
        assert counts["pending"] == 1, (counts, "صورة تنتظر مصغرتها ولم تُعدّ")
        assert counts["pending"] >= 0
    finally:
        library.close()


def test_the_pending_alert_says_whether_the_worker_is_running(tmp_path: Path) -> None:
    """«جاري التجهيز» ادّعاء عن العامل: يُقال إذا كان حياً، ويُقال العكس إن توقف."""
    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=True)

    class Worker:
        def __init__(self, running: bool) -> None:
            self.running = running

    screen = object.__new__(LibraryScreen)
    screen.library = library
    screen._thumb_failures = {}
    screen._event_notices = []
    screen._events_expanded = False
    screen.no_thumb_only = False
    screen.guessed_date_only = False
    screen.on_ui_thread = lambda work: work()
    try:
        screen.thumbs = Worker(True)
        live = " ".join(str(c.value) for c in _alert_texts(screen))
        assert "جاري تجهيز المصغرات" in live, live

        screen.thumbs = Worker(False)
        stopped = " ".join(str(c.value) for c in _alert_texts(screen))
        assert "جاري تجهيز" not in stopped, stopped
        assert "التجهيز متوقف" in stopped, stopped
    finally:
        library.close()


def test_the_missing_data_alert_follows_the_folder_back(tmp_path: Path) -> None:
    """مجلد عاد بعد غيابه: التحذير عنه ادّعاء عن القرص، فيُقاس عند الرسم."""
    import shutil

    from ui.library import LibraryScreen

    source = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source)
    library = Library(root=tmp_path / "lib", scan_now=True)

    screen = object.__new__(LibraryScreen)
    screen.library = library
    screen._thumb_failures = {}
    screen._event_notices = []
    screen._events_expanded = False
    screen.no_thumb_only = False
    screen.guessed_date_only = False
    screen.on_ui_thread = lambda work: work()
    try:
        assert "مجلد البيانات غير موجود" not in " ".join(
            str(c.value) for c in _alert_texts(screen)
        )
        shutil.rmtree(library.data_dir)
        assert "مجلد البيانات غير موجود" in " ".join(
            str(c.value) for c in _alert_texts(screen)
        ), "المجلد غاب ولم يُقل"
        library.data_dir.mkdir()
        assert "مجلد البيانات غير موجود" not in " ".join(
            str(c.value) for c in _alert_texts(screen)
        ), "المجلد عاد والتحذير باقٍ: ادّعاء عن القرص لم يُقس"
    finally:
        library.close()
