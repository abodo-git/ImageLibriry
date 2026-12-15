"""قاعدة: التحذير الذي يصف حالة يُبنى من الحالة عند كل رسم.

قيست العلّة قبل الإصلاح: ``Library._open`` يضع تقرير الفهرس التالف في
``notices`` داخل ``__init__`` - أي قبل أن توجد النافذة - و``_build_alerts``
يفرغ ``notices`` بعد بنائه. فأول إعادة بناء للشريط (مؤقت التهدئة بعد ثانيتين،
أو فشل مصغرة) كانت تمحو التحذير نهائياً. والاختبار القديم كان يقرأ الشجرة
قبل المؤقت، فيمرّ لأنه سبق العلّة لا لأنها غائبة.

ما يُقاس هنا: أن التحذير يبقى بعد إعادة بناء صريحة، وأن زوال السبب يزيله،
وأن رسالة الحدث الواحد تبقى حتى يخفيها المستخدم بنفسه.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_broken_index import break_index, library_with_one_photo
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """بلا صفحة حقيقية: تحديث أي عنصر لا معنى له، ورميه يخفي المسار الحقيقي."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def texts(control) -> str:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and isinstance(node.value, str):
            found.append(node.value)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return " ".join(found)


def test_the_corrupt_index_notice_survives_a_rebuild(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "تالف" in texts(instance.root.content)
        # إعادة بناء الشريط كما يفعلها مؤقت التهدئة تماماً
        instance._refresh_alerts()
        assert "تالف" in texts(instance.root.content), "أعاد البناء ومحا التحذير"
        instance._refresh_alerts()
        assert "تالف" in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_resolved_condition_takes_its_notice_with_it(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    # الصورة تُفسد قبل بناء الشاشة: العامل يحاول مصغرتها فيفشل ويُبقي السجلّ.
    # وكان السجلّ يُزرع على صورة سليمة، فالعامل ينجح ويمحو السجلّ في سباق:
    # قيس 3 سقوطات في 12 تشغيلاً (23:56). والسلوك المقيس هو الشريط لا سرعة
    # العامل، فالحالة تُثبَّت لا تُرجى.
    (tmp_path / "Data" / "d" / "2026-01-01_090000.jpg").write_bytes(b"not an image")
    library = Library(root=root, scan_now=True)
    # المسار الحقيقي للصورة: سجلّ مسار مخترع كان يُظهر تحذيراً عن صورة ليست في
    # المكتبة، وهو العيب نفسه في قرار 79.
    library.record_thumb_failure(
        next(iter(library.entries)), "cannot identify image file"
    )
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance._refresh_list()
        assert "تعذّر تجهيز المصغرات" in texts(instance.root.content)
        # زال السبب: الشرط لم يعد قائماً، فيجب ألا يبقى نسخة قديمة في الشريط
        instance.thumbs.stop()
        library.clear_thumb_failures()
        # البناء الكامل هو ما يقرأ الخريطة من جديد (كما يفعل عند فتح الشاشة)؛
        # إعادة رسم القائمة وحدها ترسم الخريطة القديمة التي في الذاكرة.
        instance.show_library()
        assert "تعذّر تجهيز المصغرات" not in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_one_off_event_stays_until_the_user_hides_it(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    library.notices.append("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "library.json" in texts(instance.root.content)
        instance._refresh_alerts()
        assert "library.json" in texts(instance.root.content), "أعاد البناء ومحا الحدث"
        instance._dismiss_notice("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
        assert "library.json" not in texts(instance.root.content)
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_dismissed_corrupt_report_comes_back_when_it_happens_again(
    tmp_path: Path,
) -> None:
    """الإخفاء لا يُعلّم التطبيق الصمت: تلف جديد في تشغيل لاحق يظهر من جديد.

    مكتبة يتلف فهرسها مرتين تقول شيئاً عن القرص أو الملف، ودفن ذلك بسبب
    إخفاء واحد هو أسوأ ما يمكن أن يفعله زر.
    """
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "تالف" in texts(instance.root.content)
        notice = next(
            event.text for event in instance._event_notices if "تالف" in event.text
        )
        instance._dismiss_notice(notice)
        assert "تالف" not in texts(instance.root.content)
        instance._refresh_alerts()
        assert "تالف" not in texts(instance.root.content), "عاد بعد الإخفاء"
    finally:
        instance.thumbs.stop()
        library.close()

    # التشغيل التالي: الفهرس تلف مرة أخرى
    break_index(root)
    again = Library(root=root, scan_now=True)
    second = app_module.ImageLibraryApp(FakePage(), library=again, auto_scan=False)
    try:
        assert "تالف" in texts(second.root.content), "أخفى التطبيق تلفاً جديداً"
    finally:
        second.thumbs.stop()
        again.close()


def test_the_bar_shows_three_events_and_folds_the_rest(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    for index in range(5):
        library.notices.append(f"حدث رقم {index + 1} في هذه الجلسة.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        said = texts(instance.root.content)
        assert "حدث رقم 5" in said
        assert "حدث رقم 1" not in said, "القديم يبقى على الشريط بلا سقف"
        assert "حدثان" in said and "لم تُعرض" in said
        instance._expand_events()
        said = texts(instance.root.content)
        assert "حدث رقم 1" in said and "حدث رقم 5" in said
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_session_list_keeps_twenty_and_drops_the_oldest(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    for index in range(25):
        library.notices.append(f"حدث رقم {index + 1} في هذه الجلسة.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert len(instance._event_notices) == 20
        assert instance._event_notices[-1].text == "حدث رقم 25 في هذه الجلسة."
        assert instance._event_notices[0].text == "حدث رقم 6 في هذه الجلسة."
    finally:
        instance.thumbs.stop()
        library.close()


def test_an_event_survives_leaving_the_screen_and_coming_back(tmp_path: Path) -> None:
    """العودة من التفاصيل تعيد بناء الشاشة: الحدث يبقى، لا يُمحى بالتنقّل.

    هذا مسار المستخدم الحقيقي - يفتح صورة ويرجع - وليس إعادة بناء اصطناعية.
    """
    root = library_with_one_photo(tmp_path)
    library = Library(root=root, scan_now=True)
    library.notices.append("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        assert "library.json" in texts(instance.root.content)
        entry = library.all_entries()[0]
        instance.show_detail(entry)
        instance.show_library()
        assert "library.json" in texts(instance.root.content), "ضاع الحدث بالتنقّل"
    finally:
        instance.thumbs.stop()
        library.close()


def alert_rows(control) -> list[tuple[str, str | None, object]]:
    """(النص، الخلفية، الأيقونة) لكل صف تحذير في الشجرة."""
    rows: list[tuple[str, str | None, object]] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Container) and isinstance(node.content, ft.Row):
            row = node.content
            text = next((c.value for c in row.controls if isinstance(c, ft.Text)), None)
            icon = next(
                (c.icon for c in row.controls if isinstance(c, ft.Icon)), None
            )
            if text is not None:
                rows.append((text, node.bgcolor, icon))
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return rows


def test_the_corrupt_report_does_not_look_like_a_housekeeping_note(
    tmp_path: Path,
) -> None:
    """الأخطر على الشريط لا يشبه رسالة إدارية: اللون والأيقونة يختلفان.

    «نُقل ملف» و«ما كان في الفهرس وحده لم يعد معروضاً» ليستان بخبرين مختلفين،
    ومن لا يفصل الأحمر من الأزرق عليه أن يفرّقهما بالشكل أيضاً.
    """
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    library.notices.append("تم نقل بيانات صورة واحدة من library.json إلى الفهرس.")
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        rows = alert_rows(instance.root.content)
        corrupt = next(row for row in rows if "تالف" in row[0])
        plain = next(row for row in rows if "library.json" in row[0])
        assert corrupt[1] != plain[1], "اللون نفسه لخبرين مختلفين"
        assert corrupt[2] != plain[2], "الأيقونة نفسها لخبرين مختلفين"
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_transient_line_never_pushes_the_corruption_report_down(
    tmp_path: Path,
) -> None:
    """الترتيب في الشريط يعني شيئاً: ما يطلب عملاً يعلو ما يصف عملاً جارياً.

    قيس في إطار من الشاشة الحقيقية: سطر حساب البصمة كان فوق تقرير الفهرس
    التالف، فالسطر الذي يزول وحده يزحزح التقرير الذي يحتاج قراراً. الحد الذي
    يحميه هذا الاختبار هو هذا وحده: الجاري لا يسبق تقرير التلف. الأحداث
    الأخرى تبقى بترتيب وقوعها.
    """
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    instance = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    # بعد إنشاء التطبيق: حساب الخلفية على صورة واحدة ينتهي فيمحو الحالة
    instance.thumbs.stop()
    library.colour_backfill = (0, 2)
    try:
        rows = [texts(alert) for alert in instance._build_alerts()]
        corrupt = next(index for index, row in enumerate(rows) if "تالف" in row)
        running = next(index for index, row in enumerate(rows) if "بصمة" in row)
        assert corrupt < running, "سطر الجاري سبق تقرير التلف"
    finally:
        instance.thumbs.stop()
        library.close()
