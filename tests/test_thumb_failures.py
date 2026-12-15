"""الفشل يُقال: البطاقة تعرف أن مصغرتها تعذّرت، وتحذير يذكر العدد والسبب والطريق.

القاعدة: صورة بلا مصغرة حالتان مختلفتان. واحدة تُجهَّز الآن، وواحدة تعذّرت.
خلطهما يعني صورة تالفة تنتظر إلى الأبد تحت شعار "بدون مصغرة" بلا سبب ولا مخرج.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library, photo_count, result_count
from thumbs import ThumbWorker
from ui.library import elide_middle, ltr, reason_text

BROKEN = "d/2026-02-01_030405.jpg"
ERROR = "cannot identify image file"


def make_image(path: Path, size=(320, 240), color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def make_library(tmp_path: Path, count: int = 2) -> Library:
    for index in range(count):
        make_image(
            tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg",
            color=(index * 40 % 255, 20, 30),
        )
    return Library(root=tmp_path)


def wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def walk(control) -> list[object]:
    """كل عناصر الشجرة، لقراءة ما يراه المستخدم لا ما نوى الكود."""
    found: list[object] = []
    stack = [control]
    while stack:
        current = stack.pop()
        found.append(current)
        content = getattr(current, "content", None)
        if content is not None and not isinstance(content, str):
            stack.append(content)
        for child in getattr(current, "controls", None) or []:
            stack.append(child)
        for child in getattr(current, "actions", None) or []:
            stack.append(child)
    return found


def texts(control) -> list[str]:
    return [item.value for item in walk(control) if isinstance(item, ft.Text)]


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def test_failure_map_carries_the_reason(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    # على صورة في المكتبة لا على مسار مخترع: الخريطة تقرأ صور المكتبة، وسجلّ
    # مسار لا صفّ له ولا ملف لا يصف شيئاً (قرار 79).
    photo = next(iter(library.entries))
    library.record_thumb_failure(photo, ERROR)
    try:
        assert library.thumb_failure_map() == {photo: ERROR}
    finally:
        library.close()


def test_worker_reports_the_reason_to_the_ui(tmp_path: Path) -> None:
    (tmp_path / "Data" / "d").mkdir(parents=True, exist_ok=True)
    library = make_library(tmp_path)
    (tmp_path / "Data" / BROKEN).write_bytes(b"not an image at all")
    library.scan()
    reported: list[tuple[str, str, BaseException | None]] = []
    worker = ThumbWorker(
        library, on_failed=lambda rel, raw, exc: reported.append((rel, raw, exc))
    )
    try:
        worker.start()
        assert wait_until(lambda: bool(reported))
    finally:
        worker.stop()
    assert reported[0][0] == BROKEN
    assert reported[0][1].strip()
    # الخام هو ما يُحفظ في السجل: قارئه بعد شهور يحتاج نصّ النظام لا جملة عربية
    assert library.thumb_failure_map()[BROKEN] == reported[0][1]
    assert reported[0][2] is not None


def test_retry_tries_again_and_succeeds_once_the_file_is_readable(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    broken = tmp_path / "Data" / BROKEN
    broken.write_bytes(b"not an image at all")
    library.scan()
    worker = ThumbWorker(library)
    try:
        worker.start()
        assert wait_until(lambda: len(library.thumb_failure_map()) == 1)
        worker.stop()

        # صار الملف سليماً، فإعادة المحاولة تنجح ويُمحى سجل الفشل
        make_image(broken, color=(200, 100, 50))
        assert worker.retry_failed() == 1
        assert wait_until(lambda: len(library.thumb_failure_map()) == 0)
        assert wait_until(lambda: not library.next_missing_thumbs(5))
    finally:
        worker.stop()
        library.close()


@pytest.fixture
def app(tmp_path: Path):
    library = make_library(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    # العامل متوقف قبل أول رسم: البطاقة تُفحص في حالة معروفة لا في سباق مع خيط
    instance.thumbs.stop()
    library.conn.execute("UPDATE items SET thumb = NULL, card = NULL")
    library.conn.commit()
    # الفشل يُسجَّل لصورة موجودة فعلاً في المكتبة، فالبطاقة هي التي تُفحص
    library.record_thumb_failure("d/2026-01-01_030405.jpg", ERROR)
    yield instance, page, library
    instance.thumbs.stop()
    library.close()


def test_card_says_the_thumbnail_failed_with_its_reason(app) -> None:
    instance, _page, _library = app
    instance.show_library()
    badged = [
        item
        for item in walk(instance.root)
        if isinstance(item, ft.Container) and item.tooltip == ERROR
    ]
    assert badged, "لا تلميح يحمل سبب الفشل على البطاقة"
    assert "المصغرة تعذّرت" in texts(badged[0])


def test_pending_and_failed_cards_do_not_look_the_same(app) -> None:
    instance, _page, library = app
    instance.show_library()
    assert "المصغرة تعذّرت" in set(texts(instance.root))

    library.clear_thumb_failures()
    instance.show_library()
    labels = set(texts(instance.root))
    assert "المصغرة تعذّرت" not in labels

    # البطاقة تُبنى هنا من صفٍّ لا مصغّرة له على القرص: بطاقة الصفحة تطلب
    # مصغرتها من خيط الخلفية، وسرعة القرص تحسم ما يُقرأ أوّلاً. على ويندوز وصلت
    # المصغرة قبل القراءة فظهرت صورة حقيقية، وهو سلوك صحيح، بينما كان الاختبار
    # يقيس سباقاً لا قراراً. ما يُقاس هنا: البطاقة نفسها، في الحالتين.
    entries, _total = library.page_with_total(0, 10)
    orphan = replace(entries[0], rel_path="d/pending.jpg", thumb_path=None, card_thumb=None)
    instance._thumb_failures = {}
    pending = instance._card(orphan)
    assert "بدون مصغرة" in set(texts(pending))
    assert "المصغرة تعذّرت" not in set(texts(pending))

    instance._thumb_failures = {orphan.rel_path: ERROR}
    failed = instance._card(orphan)
    assert "المصغرة تعذّرت" in set(texts(failed))
    assert "بدون مصغرة" not in set(texts(failed))


def test_alert_names_the_count_the_reason_and_the_way_out(app) -> None:
    instance, _page, _library = app
    instance.show_library()
    body = texts(instance.root)
    assert any("تعذّر تجهيز المصغرات: صورة واحدة" in text for text in body)
    # السبب بالعربية: رسالة نظام إنجليزية لا تشرح شيئاً
    assert any("الملف ليس صورة يمكن قراءتها" in text for text in body)
    assert not any(ERROR in text for text in body)
    buttons = [
        item
        for item in walk(instance.root)
        if isinstance(item, ft.TextButton) and item.content == "إعادة المحاولة"
    ]
    assert buttons, "التحذير بلا زر إعادة محاولة"


def test_retry_button_clears_the_record_and_says_how_many(app) -> None:
    instance, page, library = app
    instance.show_library()
    instance._retry_failed_thumbs()
    assert len(library.thumb_failure_map()) == 0
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar)
    assert "أُعيد فحص صورة واحدة" in snack.content.value


def test_failure_arriving_after_the_paint_reaches_the_banner(app) -> None:
    """الفشل يحدث بعد أول رسم، فالتحذير يجب أن يظهر بلا إعادة رسم يدوية."""
    instance, _page, library = app
    library.clear_thumb_failures()
    instance.show_library()
    assert not any("تعذّر تجهيز مصغرة" in text for text in texts(instance.root))

    # نافذة التهدئة تبدأ الآن: الفشل يجب أن يظهر فوراً لا بعد ثانيتين
    instance._alert_last = 0.0
    instance._alert_pending = False
    instance._on_thumb_failed("d/2026-01-02_030405.jpg", "ملف تالف", None)
    assert any("تعذّر تجهيز المصغرات: صورة واحدة" in text for text in texts(instance.root))
    # السبب الخام لا يُدرج داخل الجملة العربية: يبقى في السجل
    assert not any("ملف تالف" in text for text in texts(instance.root))


def test_the_badge_tooltip_is_arabic_and_names_the_photo(app) -> None:
    """نصّ النظام الإنجليزي كان يصل إلى الشاشة في تلميح البطاقة وحدها."""
    instance, _page, _library = app
    rel = "d/2026-01-01_030405.jpg"
    instance.show_library()
    assert rel in instance._card_slots

    raw = "cannot identify image file '/x/y.jpg'"
    instance._on_thumb_failed(rel, raw, OSError(raw))

    _frame, _media, badge = instance._card_slots[rel]
    assert badge.tooltip
    assert "cannot identify" not in badge.tooltip
    assert "2026-01-01_030405.jpg" in badge.tooltip
    # والسجل يحتفظ بالخام، فالشريط بعد إعادة التشغيل يقول السبب نفسه
    assert instance._thumb_failures[rel] == raw


def test_banner_refresh_is_throttled_while_thumbs_are_made(app, monkeypatch) -> None:
    """كل صورة تغيّر الرقم: إعادة بناء الشريط مع كل واحدة تُثقل الواجهة."""
    instance, _page, _library = app
    calls: list[int] = []
    monkeypatch.setattr(instance, "_refresh_alerts", lambda: calls.append(1))

    instance._alert_last = 0.0
    instance._alert_pending = False
    instance._queue_alerts_refresh()
    instance._alert_pending = True  # مؤقت التهدئة مهّد بالفعل
    instance._queue_alerts_refresh()
    assert len(calls) == 1


def test_counts_are_written_in_arabic() -> None:
    """رقم بجانب مفرد ليس عربياً: "1 صورة" خطأ، والصواب "صورة واحدة"."""
    assert photo_count(0) == "لا صور"
    assert photo_count(1) == "صورة واحدة"
    assert photo_count(2) == "صورتان"
    assert photo_count(3) == "3 صور"
    assert photo_count(10) == "10 صور"
    assert photo_count(11) == "11 صورة"
    assert result_count(1) == "نتيجة واحدة"
    assert result_count(3) == "3 نتائج"
    assert result_count(11) == "11 نتيجة"


def test_known_reasons_are_arabic_and_unknown_is_not_invented() -> None:
    assert (
        reason_text("cannot identify image file '/x/a.jpg'")
        == "الملف ليس صورة يمكن قراءتها"
    )
    assert (
        reason_text("image file is truncated (12 bytes not processed)")
        == "الملف ناقص أو تالف"
    )
    assert reason_text("something exotic") is None


def test_path_line_is_left_aligned_and_carries_the_full_path(app) -> None:
    """المحاذاة تُقاس من خصائص العنصر لا من صورة: Alignment مطلق لا يتبع RTL."""
    instance, _page, library = app
    instance.show_library()
    full = str(library.data_dir / "d/2026-01-01_030405.jpg")
    found = [
        item
        for item in walk(instance.root)
        if isinstance(item, ft.Text) and item.tooltip == full
    ]
    assert found, "لا نص يحمل المسار الكامل في تلميحه"
    line = found[0]
    assert line.no_wrap is True
    assert line.overflow == ft.TextOverflow.CLIP
    assert "\u2066" in line.value and "\u2069" in line.value
    # مسار طويل يُختصر من وسطه: يبدأ بالجذر وينتهي باسم الملف، والنقاط تقول ذلك
    assert "2026-01-01_030405.jpg" in line.value
    # التوقع من دالة القص نفسها لا من تخمين طول مجلد مؤقت على نظام ما
    assert line.value == ltr(elide_middle(full))
    assert line.value.startswith("\u2066") and line.value.endswith("\u2069")

    wrappers = [
        item
        for item in walk(instance.root)
        if isinstance(item, ft.Container) and item.content is line
    ]
    assert wrappers and wrappers[0].alignment == ft.Alignment.CENTER_LEFT


def test_elide_middle_takes_strings_and_nothing_else() -> None:
    """القاعدة تُختبر بنصوص: لا مجلد مؤقت على أي نظام يقرر هل تنجح."""
    name = "2026-12-07_02262.jpg"
    assert elide_middle("/a/b.jpg") == "/a/b.jpg"
    assert elide_middle("C:\\a\\b.jpg") == "C:\\a\\b.jpg"
    assert elide_middle("") == ""
    assert elide_middle(None) == ""

    # عند الحد بالضبط لا قطع، وبعده بحرف واحد يُقطع
    at_limit = "/" + "x" * (72 - len(name) - 2) + "/" + name
    assert len(at_limit) == 72
    assert elide_middle(at_limit) == at_limit
    assert elide_middle(at_limit + "x") != at_limit + "x"

    # طويل، بالفاصلين: الجذر يُقطع، والمجلد واسم الملف يبقيان
    for root, separator in (("/root/library", "/"), ("C:\\root\\library", "\\")):
        path = root + separator + ("مجلد-طويل" + separator) * 12 + name
        short = elide_middle(path)
        assert len(short) < len(path)
        assert short.startswith("…")
        assert short.endswith(name)
        # آخر مجلد يبقى: هو ما يقول أين الصورة
        assert short.endswith("مجلد-طويل" + separator + name)
        # والجذر يُقطع: هو ما يعرفه المستخدم سلفاً
        assert root not in short

    # مسار ينتهي بفاصل: يُقطع بنقاط ولا ينهار
    deep = "/" + ("segment12" + "/") * 12
    assert elide_middle(deep).endswith("…")

    # اسم عربي طويل يبقى كاملاً
    arabic = "اسم-عربي-طويل-جداً" * 5 + ".jpg"
    assert elide_middle("/root/" + arabic).endswith(arabic)


def test_elision_keeps_the_folder_that_says_where_the_photo_is() -> None:
    """المجلد هو ما يقول أين الصورة، والجذر يعرفه المستخدم سلفاً.

    القطع من الوسط كان يُبقي الجذر ويرمي المجلد العربي، فيصير السطر عنواناً
    لا مكاناً. هنا يُقطع الجذر ويبقى المجلد واسم الملف.
    """
    path = "/tmp/ui-filter/Data/" + "مجلد/" * 8 + "طبيعة/2026-09-04_101010.jpg"
    short = elide_middle(path)
    assert len(short) <= 72
    assert short.endswith("طبيعة/2026-09-04_101010.jpg"), short
    assert "/tmp/" not in short, short
