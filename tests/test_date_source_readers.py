"""كل قارئ لعمود ``date_source``، وحكمه على القيمة الجديدة ``user``.

لماذا هذا الملف: ``user`` قيمة جديدة في عمود يقرأه كود كثير. وكل قارئ لا
يعرفها يسقط في فرعه الأخير بلا صوت، والفرع الأخير في هذا العمود يعني عادة
«مصدر غير معروف» أو «تاريخ مخمَّن» - أي أن التطبيق يخبر صاحبه بشيء غير
صحيح عن تاريخ كتبه بيده هو. فالجدول هنا هو الحكم لكل قارئ مكتوباً، والفحص
يمشي على الكود ليجد قارئاً سابعاً لم يُكتب له حكم.

القرّاء كما هي في الكود عند كتابة هذا الملف:

1. ``ui/detail.py`` جملة «من أين جاء التاريخ» في نافذة التصحيح
   (``core.date_source_note``): لها جملة خاصة بـ``user``: «كتبته أنت».
2. ``ui/detail.py`` سطور التحذير في بطاقة التفاصيل (ثلاثة: mtime، name،
   بلا مصدر): لا سطر لـ``user``، وهذا صحيح - تاريخه هو ليس تخميناً ولا
   يحتاج تحذيراً، ووجوده في العمود لا يعني أن أحداً خمّنه.
3. ``core.is_guessed_date_source`` / ``paths_with_guessed_date``: ``user``
   ليس مخمَّناً، فالصورة تخرج من شريحة «تاريخ مخمَّن» بعد التصحيح.
4. ``core.count_date_disagreements``: مقامه ``date_source = 'name'``، فالصف
   المصحَّح يخرج منه - وإلا عدّ التصحيح نفسه خلافاً وأفسد الرقم الذي
   يُطلب من مكتبة المستخدم.
5. ``core.Library._insert_entry`` / الفحص (``scan_one``): يكتبان name/exif/
   mtime عند الإدخال؛ ``user`` لا يأتي منهما، فلا يتغيّر فيهما شيء.
6. ``core.Library.correct_dates``: «اقرأ من الاسم» يمرّر ``name``، والمكتوب
   بيده يمرّر ``user``.
7. الترحيل (``record_date_sources``): يكتب ``name`` للصفوف القديمة التي لا
   مصدر لها؛ لا يلمس ``user``.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import flet as ft
import pytest
from test_date_correction import walk
from test_detail_at_the_minimum_size import finish, library_with, open_detail_at
from test_guessed_date_filter import make_library

import core
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


# الحكم لكل قارئ، مكتوباً. المصدر الجديد يُضاف إلى core.KNOWN_DATE_SOURCES
# أولاً، ثم يُكتب حكمه هنا، وإلا فشل الفحص.
READER_VERDICTS = {
    "dialog_note": "جملة خاصة: التاريخ الحالي كتبته أنت",
    "panel_warning": "لا سطر تحذير: تاريخه ليس تخميناً",
    "guessed_chip": "خارج الشريحة: user ليس مخمَّناً",
    "disagreement_denominator": "خارج المقام: المصحَّح ليس خلافاً",
    "insert_and_scan": "لا يكتبهما user، فلا تغيير",
    "correct_dates": "من الاسم name، والمكتوب user",
    "migration_backfill": "يكتب name لصفوف بلا مصدر، ولا يلمس user",
}


def test_no_source_is_compared_that_the_app_does_not_know() -> None:
    """مصدر يُقارن به في الكود ولم يُعلن: يسقط في فرع لا يعرفه أحد."""
    pattern = re.compile(r"date_source\s*(?:==|=)\s*['\"]([a-z_]+)['\"]")
    seen: dict[str, list[str]] = {}
    root = Path(__file__).resolve().parent.parent
    files = [root / "core.py", *sorted((root / "ui").glob("*.py"))]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            # اسم الملف وحده: الرسالة تقول أين، والمقارنة ليست مساراً.
            seen.setdefault(match.group(1), []).append(path.name)
    assert seen, "لم يُقرأ أي مصدر: النمط نفسه صار لا يطابق شيئاً"
    unknown = {
        source: where
        for source, where in seen.items()
        if source not in core.KNOWN_DATE_SOURCES
    }
    assert not unknown, f"مصدر تاريخ لا يعرفه KNOWN_DATE_SOURCES: {unknown}"


def test_every_declared_source_has_its_own_sentence() -> None:
    """لكل مصدر معلن جملته، ولا واحد منها يسقط في جملة «لا يُعرف»."""
    notes = {source: core.date_source_note(source) for source in core.KNOWN_DATE_SOURCES}
    assert len(set(notes.values())) == len(notes), f"جملتان متطابقتان لمصدرين: {notes}"
    unknown = core.date_source_note(None)
    for source, note in notes.items():
        assert note != unknown, f"المصدر {source} يقول «لا يُعرف»"
        assert note.strip(), f"المصدر {source} بلا جملة"


def test_the_guessed_set_holds_only_sources_the_app_declares() -> None:
    """«مخمَّن» لا يحتوي مصدراً غير معلن، وuser ليس منه."""
    for source in core.GUESSED_DATE_SOURCES:
        assert source is None or source in core.KNOWN_DATE_SOURCES, source
    assert not core.is_guessed_date_source(core.DATE_SOURCE_USER)
    assert core.is_guessed_date_source("mtime")
    assert core.is_guessed_date_source(None)
    assert not core.is_guessed_date_source("name")
    assert not core.is_guessed_date_source("exif")


def test_a_typed_date_is_stored_as_his_and_survives_a_rescan(tmp_path: Path) -> None:
    """تاريخ كتبه بيده: يُنسب إليه، ويبقى بعد فحص كامل، ويخرج من «مخمَّن»."""
    library = make_library(tmp_path, ["mtime"])
    try:
        rel = "d/IMG_0001.jpg"
        assert library.paths_with_guessed_date() == [rel]
        library.set_date(library.entries[rel], datetime(2015, 1, 1), True)
        row = library.row(rel)
        assert row is not None
        assert row["date_source"] == "user", "تاريخه نُسب إلى وقت الملف لا إليه"
        assert library.paths_with_guessed_date() == [], (
            "صورة صحّحها بيده بقيت في شريحة «تاريخ مخمَّن»"
        )

        library.scan()
        row = library.row(rel)
        assert row is not None
        assert row["date"] == "2015-01-01 00:00:00"
        assert row["date_source"] == "user"
    finally:
        library.close()


def test_a_typed_date_leaves_the_disagreement_count(
    tmp_path: Path, monkeypatch
) -> None:
    """المصحَّح بيده ليس خلافاً بين الاسم والصورة، ولا يُعدّ في المقام."""
    library = make_library(tmp_path, ["name"])
    try:
        rel = "d/IMG_0001.jpg"
        monkeypatch.setattr(
            core, "exif_taken_at", lambda path: datetime(2019, 3, 4, 20, 0)
        )
        disagreeing, considered = library.count_date_disagreements()
        assert (disagreeing, considered) == (1, 1), "الخلاف لم يُقس أصلاً"

        library.set_date(library.entries[rel], datetime(2015, 1, 1), True)
        assert library.count_date_disagreements() == (0, 0), (
            "تاريخه هو ما زال يُعدّ خلافاً بين الاسم والصورة"
        )
    finally:
        library.close()


def test_a_date_read_from_the_name_is_not_attributed_to_him(tmp_path: Path) -> None:
    """«اقرأ من الاسم» يقرأ الاسم: المصدر name، لا user."""
    library = make_library(tmp_path, ["mtime"])
    try:
        rel = "d/IMG_0001.jpg"
        library.conn.execute(
            "UPDATE items SET rel_path = ?, folder = ? WHERE rel_path = ?",
            ("d/2026-05-01_101010.jpg", "d", rel),
        )
        library.conn.commit()
        # ``load`` حُذف (قرار 64): تُقرأ الشاشة من فهرس مفتوح من جديد، كما في إقلاع.
        library.close()
        library = Library(root=tmp_path, scan_now=False)
        report = library.correct_dates(
            [library.entries["d/2026-05-01_101010.jpg"]], from_name=True
        )
        assert report.changed == 1, report
        row = library.row("d/2026-05-01_101010.jpg")
        assert row is not None
        assert row["date_source"] == "name", "تاريخ الاسم نُسب إلى يد صاحبه"
    finally:
        library.close()


def test_the_dialog_says_a_typed_date_is_his(tmp_path: Path) -> None:
    """نافذة التصحيح تقول «كتبته أنت»، لا «لا يُعرف من أين جاء»."""
    library = library_with(1, tmp_path)
    try:
        entry = library.all_entries()[0]
        library.set_date(entry, entry.date, entry.time_known)
        instance, _body, _viewport = open_detail_at(library, 920, 640)
        instance._date_dialog(entry)
        texts = [
            node.value
            for node in walk(instance.page.dialogs[-1])
            if isinstance(node, ft.Text) and isinstance(node.value, str)
        ]
        assert any("كتبته أنت" in value for value in texts), texts
        assert not any(value == core.UNKNOWN_DATE_SOURCE_NOTE for value in texts), (
            "تاريخه ظهر كمصدر مجهول"
        )
    finally:
        finish(instance, library)


def test_the_panel_does_not_warn_about_a_date_he_wrote(tmp_path: Path) -> None:
    """بطاقة التفاصيل لا تحذّره من تاريخه هو: لا سطر تحذير ظاهر."""
    library = library_with(1, tmp_path)
    try:
        # من المسار الحقيقي: تاريخه هو، مكتوباً بيده
        entry = library.all_entries()[0]
        library.set_date(entry, entry.date, entry.time_known)
        instance, _body, _viewport = open_detail_at(library, 920, 640)
        warnings = {
            "هذا التاريخ من وقت تعديل الملف، لا من الصورة",
            "هذا التاريخ من اسم الملف، وقد يخالف تاريخ الصورة",
            "لا يُعرف من أين جاء هذا التاريخ، فتحقّق منه قبل أن تعتمد عليه",
        }
        shown = [
            node.value
            for node in walk(instance.root)
            if isinstance(node, ft.Text) and node.value in warnings
            and node.visible is not False
        ]
        assert shown == [], f"تحذير عن تاريخ كتبه بيده: {shown}"
    finally:
        finish(instance, library)
