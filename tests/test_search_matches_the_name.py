"""البحث يجد ما في الاسم، ولا يجد ما في أجزاء الثانية من الطابع الزمني.

الرقم في اسم الصورة يُبحث عنه، والتاريخ يُبحث كما يُعرض (إلى الدقيقة). أما
أجزاء الثانية في العمود المخزَّن فليست شيئاً يراه أحد ولا يقصده أحد: قيس أن
بحث «3» في مكتبة عشر صور يطابق ثمانياً، لأن «…844178» فيها 3.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

import core
from core import Library

NAMES = ("قطة", "قطة2", "قطة 3", "بحر.الساحل")


def library_with(tmp_path: Path) -> Library:
    for name in NAMES:
        path = tmp_path / "Data" / "a" / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 30), (10, 20, 30)).save(path)
    library = Library(root=tmp_path, scan_now=True)
    # تاريخ ثابت لا يحمل 3: البحث عن رقم في الاسم يجب أن يُقاس على الاسم وحده،
    # ولا يكون رهناً بدقيقة التشغيل (سقط هذا الاختبار على ويندوز لأن الساعة
    # كانت 16:13 فصار «3» يطابق تاريخ كل صورة).
    library.conn.execute("UPDATE items SET date = '2020-01-01 00:00:00'")
    library.conn.commit()
    # ``load`` حُذف (قرار 64): فهرس مفتوح من جديد، والفهرس النصي يُبنى بعده.
    library.close()
    library = Library(root=tmp_path, scan_now=False)
    library.ensure_search_index()
    return library


def names_for(library: Library, query: str) -> list[str]:
    return sorted(entry.name for entry in library.search(query))


def test_the_seconds_fraction_is_not_searchable(tmp_path: Path) -> None:
    """أجزاء الثانية ليست شيئاً يراه أحد: تاريخ فيه .799039 لا يُطابَق بـ«79»."""
    library = library_with(tmp_path)
    try:
        library.conn.execute(
            "UPDATE items SET date = '2020-01-01 00:00:00.799039'"
        )
        library.conn.commit()
        library._set_meta(core._SEARCH_META, "ready")
        library.conn.commit()
        library._search_ready = False
        assert library.ensure_search_index() is not None

        assert names_for(library, "79") == [], "المسار النصّي يطابق أجزاء الثانية"
        assert names_for(library, "799") == [], "فهرس المحارف يطابق أجزاء الثانية"
        # والتاريخ نفسه ما زال يُبحث كما يُعرض.
        assert names_for(library, "2020-01-01 00:00") == sorted(NAMES)
    finally:
        library.close()


def test_the_name_still_matches_in_every_spelling(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    try:
        assert names_for(library, "قطة") == ["قطة", "قطة 3", "قطة2"]
        assert names_for(library, "قطة2") == ["قطة2"]
        assert names_for(library, "بح") == ["بحر.الساحل"]
        assert names_for(library, "الساحل") == ["بحر.الساحل"]
        assert names_for(library, "بحر الساحل") == ["بحر.الساحل"]
        assert names_for(library, "3") == ["قطة 3"]
    finally:
        library.close()


def test_the_date_is_searchable_as_it_is_shown(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    try:
        stored = library.conn.execute("SELECT date FROM items LIMIT 1").fetchone()["date"]
        shown = stored[:16]  # ما يُعرض على البطاقة: إلى الدقيقة
        assert names_for(library, shown) == sorted(NAMES), shown
    finally:
        library.close()


def test_the_trigram_index_does_not_index_the_seconds_fraction(tmp_path: Path) -> None:
    """فهرس المحارف الثلاثة كان يفهرس عمود التاريخ الخام: «799» يطابق كل صورة.

    القياس هنا نتيجة البحث لا وجود الفهرس: الطابع الزمني وحده يحمل 799، ولا
    اسم فيه 799، فالصحيح ألّا يُطابق شيء — في المسارين.
    """
    library = library_with(tmp_path)
    try:
        library.conn.execute(
            "UPDATE items SET date = '2026-01-01 10:00:00.799039'"
        )
        library.conn.commit()
        library._set_meta(core._SEARCH_META, "ready")  # نسخة قديمة: يُبنى
        library.conn.commit()
        library._search_ready = False
        assert library.needs_search_index, "الفهرس القديم لم يُطلب بناؤه"
        assert library.ensure_search_index() is not None
        assert names_for(library, "799") == [], "أجزاء الثانية في فهرس المحارف"
        # والمسار النصّي كذلك.
        library._search_ready = False
        assert names_for(library, "79") == []
        assert names_for(library, "قطة2") == ["قطة2"]
        assert names_for(library, "بحر الساحل") == ["بحر.الساحل"]
    finally:
        library.close()


def test_an_interrupted_build_is_finished_at_the_next_open(tmp_path: Path) -> None:
    """علامة «قيد البناء» تُكتب قبل العمل: انقطاع يتركها، فيُعاد البناء."""
    library = library_with(tmp_path)
    library._set_meta(core._SEARCH_META, "building")
    library.conn.commit()
    library.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        assert reopened.needs_search_index, "علامة قيد البناء لم تُقرأ"
        assert reopened.ensure_search_index() is not None
        assert reopened._search_ready
        assert [e.name for e in reopened.search("قطة2")] == ["قطة2"]
        assert reopened._meta(core._SEARCH_META) == core._SEARCH_READY
    finally:
        reopened.close()


def test_the_build_marks_itself_before_it_starts(tmp_path: Path, monkeypatch) -> None:
    """علامة «قيد البناء» تُكتب قبل العمل لا بعده.

    الترتيب هو ما يجعل انقطاعاً في المنتصف يُعاد: لو كُتبت العلامة بعد الإتمام
    لما وُجدت في إقلاع تالٍ بعد انقطاع، فبقي الفهرس نصف مبني وعلمه «جاهز».
    """
    library = library_with(tmp_path)
    try:
        library._set_meta(core._SEARCH_META, "ready")
        library.conn.commit()
        library._search_ready = False
        assert library.needs_search_index

        written: list[str] = []
        real_set = core.Library._set_meta

        def record(self, key, value):
            if key == core._SEARCH_META:
                written.append(value)
            return real_set(self, key, value)

        monkeypatch.setattr(core.Library, "_set_meta", record)
        assert library.ensure_search_index() is not None
        monkeypatch.undo()

        assert written == [core._SEARCH_BUILDING, core._SEARCH_READY], written
        assert library._meta(core._SEARCH_META) == core._SEARCH_READY
        assert not library.needs_search_index, "الفهرس الجاهز يُطلب بناؤه مرة أخرى"
    finally:
        library.close()


def test_a_search_that_matches_only_a_missing_photo_says_so(tmp_path: Path) -> None:
    """صورة عرف الفهرس أن ملفها ذهب: البحث لا يمشي عليها، والعدّ يقول صفراً.

    صفر بلا كلمة يُقرأ «ليست في مكتبتي»، وهي فيه: اسمها وتاريخها محفوظان. فيُقال
    العدد في سطر العدّ.
    """
    from ui.library import LibraryScreen

    library = library_with(tmp_path)
    try:
        (tmp_path / "Data" / "a" / "بحر.الساحل.jpg").unlink()
        library.scan()
        # «الساحل» في اسم واحد فقط، وملفه ذهب: النتيجة صفر ولا كلمة عن السبب.
        assert [e.name for e in library.search("الساحل")] == []
        assert library.count_matching(None, "الساحل", None, "missing") == 1

        screen = object.__new__(LibraryScreen)
        screen.library = library
        screen.active_category = None
        screen.query = "الساحل"
        screen.hide_duplicates = False
        screen.no_thumb_only = False
        screen.guessed_date_only = False
        screen._total = 0
        line = LibraryScreen._count_line(screen)
        assert "وفي المفقود" in line, line
        assert "مطابقة" in line, line

        screen.query = "قطة"
        assert "وفي المفقود" not in LibraryScreen._count_line(screen)
    finally:
        library.close()


def test_a_bare_digit_asks_about_the_name_not_the_date(tmp_path: Path) -> None:
    """«1» ليست تاريخاً: تاريخ كل صورة 2020-01-01 فيه 1، فكانت تطابق الكل.

    قيس على مكتبة 250 صورة: بحث «صورة 1» يعطي 250 نتيجة (الكل) لأن تاريخها
    يحمل 1. وبعد الإصلاح يعطي ما في اسمه أو مساره 1 فقط.
    """
    library = library_with(tmp_path)
    try:
        assert core.looks_like_a_date("2026")
        assert core.looks_like_a_date("2026-09")
        assert core.looks_like_a_date("09-01")
        assert not core.looks_like_a_date("1")
        assert not core.looks_like_a_date("25")
        # «قطة» اسمها ومسارها بلا 1، وتاريخها (‏2020-01-01) فيه 1.
        assert "قطة" not in names_for(library, "1"), "الرقم المجرّد طابق التاريخ"
        # والكلمة التي تشبه تاريخاً تسأل التاريخ.
        assert "قطة" in names_for(library, "2020-01-01")
    finally:
        library.close()


def test_the_path_is_asked_only_when_the_query_looks_like_one(tmp_path: Path) -> None:
    """ما يُرى على البطاقة هو الاسم؛ المسار يُسأل لمن يكتب مساراً أو امتداداً.

    قيس على 250 صورة اسمها «صورة 0»… ومسارها «a/IMG_0000»…: بحث «0» يعطي 43
    (ما في اسمه 0) لا 250، وبحث «1» يعطي 133، وبحث «a/» يعطي 250 (مسار).
    """
    library = library_with(tmp_path)
    try:
        assert core.looks_like_a_path("a/IMG_1")
        assert core.looks_like_a_path("صور/قديمة")
        assert core.looks_like_a_path("jpg")
        assert core.looks_like_a_path(".png")
        assert not core.looks_like_a_path("1")
        assert not core.looks_like_a_path("قطة")
        # «a/» مسار المجلد: يطابق كل ما فيه.
        assert sorted(names_for(library, "a/")) == sorted(NAMES)
        # ورقم من الاسم لا يجلب ما في مساره رقم: «3» تجد «قطة 3» وحدها.
        assert names_for(library, "3") == ["قطة 3"]
        # وامتداد الصور يُوجد صور المكتبة.
        assert sorted(names_for(library, "jpg")) == sorted(NAMES)

        # صورة في مجلد اسمه فيه رقم، واسمها بلا رقم: رقم الاستعلام لا يجلبها
        # من مسارها، وكتابة المسار نفسه تجلبها.
        extra = tmp_path / "Data" / "f1" / "جبل.jpg"
        extra.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 30), (1, 2, 3)).save(extra)
        library.scan()
        assert "جبل" not in names_for(library, "1"), "المسار سُئل عن رقم من الاسم"
        assert "جبل" in names_for(library, "f1/"), "المسار لم يُسأل حين كُتب مساراً"
    finally:
        library.close()
