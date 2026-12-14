"""«مجموعة مكررة» ادّعاء عن الملفات، لا عن إعلان قديم.

المجموعة تُعلَن بفعل صاحب المكتبة، ثم يُبنى الشريط من الذاكرة: فملف تغيّر من
خارج البرنامج يبقى داخل مجموعة ليست له، وملف ذهب يبقى عضواً. القياس هنا رخيص
بحسب ما طلبه صاحب المكتبة: وجود الملف، وحجمه، ووقت تعديله — ولا تُقرأ بايتات.
والبصمة الكاملة تبقى في ``dedupe_group`` لحظة النقل، كما كانت.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

from core import Library


def library_with_pair(tmp_path: Path, colour=(10, 20, 30)) -> tuple[Library, Path, Path]:
    first = tmp_path / "Data" / "a" / "p1.jpg"
    second = tmp_path / "Data" / "a" / "p2.jpg"
    for path in (first, second):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), colour).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    library.link_duplicates(["a/p1.jpg", "a/p2.jpg"])
    return library, first, second


def test_a_freshly_declared_group_is_reported_as_declared(tmp_path: Path) -> None:
    library, _first, _second = library_with_pair(tmp_path)
    try:
        state = library.duplicate_groups_state()
        assert len(state.intact) == 1
        assert state.changed == [] and state.broken == []
        assert state.total == 1
    finally:
        library.close()


def test_a_member_replaced_outside_the_program_is_not_called_identical(
    tmp_path: Path,
) -> None:
    library, _first, second = library_with_pair(tmp_path)
    try:
        # المحتوى والحجم يتغيّران معاً: أرخص ما يمكن قياسه يكفي للتمييز.
        Image.new("RGB", (80, 40), (200, 10, 10)).save(second)
        state = library.duplicate_groups_state()
        assert state.intact == []
        assert state.changed == [["a/p1.jpg", "a/p2.jpg"]]
    finally:
        library.close()


def test_a_member_whose_file_is_gone_is_its_own_state(tmp_path: Path) -> None:
    library, _first, second = library_with_pair(tmp_path)
    try:
        second.unlink()
        state = library.duplicate_groups_state()
        assert state.intact == []
        assert state.broken == [["a/p1.jpg", "a/p2.jpg"]]
        assert state.changed == []
    finally:
        library.close()


def test_a_verified_group_is_stamped_so_the_count_rests_on_a_check(
    tmp_path: Path,
) -> None:
    """التحقق الكامل يختم الحالة: بعدها العدّ مبني على قراءة لا على إعلان."""
    library, _first, second = library_with_pair(tmp_path)
    try:
        assert library.verify_duplicate_group(["a/p1.jpg", "a/p2.jpg"]).ok
        Image.new("RGB", (80, 40), (200, 10, 10)).save(second)
        assert library.duplicate_groups_state().changed
    finally:
        library.close()


def test_hiding_duplicates_only_hides_groups_that_are_still_identical(
    tmp_path: Path,
) -> None:
    """«إخفاء المكرر» كان يخفي صورة بدعوى قديمة، فيغيب من الشبكة ما ليس مكرراً."""
    library, _first, second = library_with_pair(tmp_path)
    try:
        assert library.dedupe_excluded() == ["a/p1.jpg"]
        Image.new("RGB", (80, 40), (200, 10, 10)).save(second)
        assert library.dedupe_excluded() == [], "أُخفيت صورة بدعوى لم تعد قائمة"
    finally:
        library.close()


def test_the_stamps_survive_a_restart_and_a_rewrite_of_the_table(
    tmp_path: Path,
) -> None:
    """الجدول يُعاد بناؤه من الذاكرة: الحالات تُقرأ قبل الحذف وتُكتب معه."""
    library, _first, second = library_with_pair(tmp_path)
    try:
        library.unlink_duplicate("a/p2.jpg")  # يُعيد كتابة الجدول من الذاكرة
        library.link_duplicates(["a/p1.jpg", "a/p2.jpg"])
        Image.new("RGB", (80, 40), (200, 10, 10)).save(second)
        assert library.duplicate_groups_state().changed, "ضاعت الحالات في إعادة الكتابة"
    finally:
        library.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        assert reopened.duplicate_groups_state().changed, "ضاعت الحالات في إعادة التشغيل"
    finally:
        reopened.close()


def test_a_legacy_group_without_stamps_is_stamped_once_and_said(
    tmp_path: Path,
) -> None:
    """مجموعة ورثت من نسخة أقدم: لا تُدّعى مطابقة قبل أن تُقاس."""
    library, _first, _second = library_with_pair(tmp_path)
    library.close()
    # حالة ما قبل الأعمدة: صفوف بلا حجم ولا طابع
    conn = sqlite3.connect(tmp_path / "library.db")
    with conn:
        conn.execute("UPDATE duplicate_members SET size = NULL, mtime = NULL")
    conn.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        stamps = reopened._member_stamps()
        assert all(size is not None and mtime is not None for size, mtime in stamps.values())
        assert len(reopened.duplicate_groups_state().intact) == 1
    finally:
        reopened.close()


def test_rewriting_the_table_keeps_the_stamps(tmp_path: Path) -> None:
    """الجدول يُعاد بناؤه من الذاكرة عند كل فصل أو دمج أو إخفاء.

    والحالات ليست في الذاكرة، فإعادة البناء بلا قراءتها قبل الحذف تمحوها —
    وتصير كل مجموعة بعد أول فصل «لم تُقس»، أي ادّعاء بلا قياس.
    """
    library, _first, second = library_with_pair(tmp_path)
    try:
        Image.new("RGB", (80, 40), (200, 10, 10)).save(second)
        assert library.duplicate_groups_state().changed
        library._save_groups()  # ما يفعله كل كاتب للمجموعات
        assert library.duplicate_groups_state().changed, "محا الحالات عند إعادة البناء"
    finally:
        library.close()
