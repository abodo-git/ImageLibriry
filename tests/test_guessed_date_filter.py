"""شريحة «تاريخ مخمَّن»: تجد ما لا يُوجد اليوم إلا بفتح الصور واحدة واحدة.

وشرطها من ``core.GUESSED_DATE_SOURCES`` نفسها التي تقرأها لوحة التفاصيل:
الشريحة تعدّ، واللوحة تحكم على الصورة الواحدة، فلو اختلفتا لقال التطبيق
الحقيقة الواحدة بطريقتين وإحداهما خطأ. والاختبار يأخذ صفّاً تعدّه الشريحة
ويثبت أن اللوحة تسمّيه مخمَّناً.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import core
import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, sources: list[str | None]) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index, _source in enumerate(sources):
        Image.new("RGB", (200, 150), (30 + index * 20, 90, 160)).save(
            folder / f"IMG_000{index + 1}.jpg"
        )
    library = Library(root=root)
    library.scan()
    for index, source in enumerate(sources):
        library.conn.execute(
            "UPDATE items SET date_source = ? WHERE rel_path = ?",
            (source, f"d/IMG_000{index + 1}.jpg"),
        )
    library.conn.commit()
    # ``load`` حُذف (قرار 64): فهرس مفتوح من جديد هو ما تقرأه الشاشة عند الإقلاع.
    library.close()
    library = Library(root=root, scan_now=False)
    return library


def test_the_filter_finds_exactly_the_guessed_dates(tmp_path: Path) -> None:
    library = make_library(tmp_path, ["name", "exif", "mtime", None])
    try:
        found = sorted(library.paths_with_guessed_date())
        assert found == ["d/IMG_0003.jpg", "d/IMG_0004.jpg"], found
    finally:
        library.close()


def test_the_chip_counts_what_the_filter_returns(tmp_path: Path) -> None:
    library = make_library(tmp_path, ["name", "mtime", None])
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        assert app._guessed_date_label() == "تاريخ مخمَّن (صورتان)"
        assert len(app._guessed_date_paths()) == 2
    finally:
        library.close()


def test_a_row_the_chip_counts_is_a_row_the_panel_calls_guessed(
    tmp_path: Path,
) -> None:
    """الشرط واحد: ما تعدّه الشريحة مخمَّناً تسمّيه اللوحة مخمَّناً.

    لو اختلفا لصار في التطبيق حكمان على التاريخ نفسه، وأحدهما خطأ.
    """
    library = make_library(tmp_path, ["name", "exif", "mtime", None])
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        counted = library.paths_with_guessed_date()
        assert counted, "لا صفوف مخمَّنة، فلا يقيس الاختبار شيئاً"

        for rel_path in counted:
            source = library.row(rel_path)["date_source"]
            assert core.is_guessed_date_source(source), (
                f"الشريحة تعدّه مخمَّناً والقاعدة تقول غير ذلك: {rel_path}"
            )
            app.show_detail(library.entries[rel_path])
            said = [
                control.value
                for control in _walk(app.root.content)
                if isinstance(control, ft.Text)
                and isinstance(control.value, str)
                and control.visible
            ]
            assert any(
                line.startswith("لا يُعرف من أين جاء هذا التاريخ")
                or line.startswith("هذا التاريخ من وقت تعديل الملف")
                for line in said
            ), f"اللوحة لا تسمّي تاريخ {rel_path} مخمَّناً: {said}"

        # والنقيض: صفّ لم تعدّه الشريحة لا يُقال عنه مخمَّن
        for rel_path in ("d/IMG_0001.jpg", "d/IMG_0002.jpg"):
            assert not core.is_guessed_date_source(
                library.row(rel_path)["date_source"]
            )
            app.show_detail(library.entries[rel_path])
            said = [
                control.value
                for control in _walk(app.root.content)
                if isinstance(control, ft.Text)
                and isinstance(control.value, str)
                and control.visible
            ]
            assert not any(
                line.startswith("لا يُعرف من أين جاء هذا التاريخ")
                or line.startswith("هذا التاريخ من وقت تعديل الملف")
                for line in said
            ), said
    finally:
        library.close()


def _walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions", "title"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_the_disagreement_count_needs_both_dates_and_counts_the_day(
    tmp_path: Path, monkeypatch
) -> None:
    """المقام ليس كل المكتبة: صورة بلا أحد التاريخين لا يمكن أن تخالف.

    ويُقاس على مستوى اليوم: ساعة في الاسم وساعة أخرى في البيانات ليست خلافاً.
    """
    from datetime import datetime

    library = make_library(tmp_path, ["name", "name", "name"])
    try:
        rels = ["d/IMG_0001.jpg", "d/IMG_0002.jpg", "d/IMG_0003.jpg"]
        for rel in rels:
            library.conn.execute(
                "UPDATE items SET date = '2019-03-04 10:10:10',"
                " date_source = 'name' WHERE rel_path = ?",
                (rel,),
            )
        library.conn.commit()

        taken = {
            rels[0]: datetime(2019, 3, 4, 18, 0),   # اليوم نفسه: ليس خلافاً
            rels[1]: datetime(2017, 1, 1, 9, 0),    # يوم آخر: خلاف
            rels[2]: None,                          # بلا بيانات: خارج المقام
        }
        monkeypatch.setattr(core, "exif_taken_at", lambda path: taken[
            "d/" + Path(path).name
        ])

        assert library.count_date_disagreements() == (1, 2)

        # ومخزَّنة: النداء الثاني لا يعيد الفتح
        calls = {"n": 0}
        monkeypatch.setattr(
            core, "exif_taken_at", lambda path: calls.__setitem__("n", calls["n"] + 1)
        )
        assert library.count_date_disagreements() == (1, 2)
        assert calls["n"] == 0, "أُعيد الحساب رغم أنه مخزَّن"
    finally:
        library.close()


def test_the_chip_tooltip_carries_both_numbers(tmp_path: Path) -> None:
    library = make_library(tmp_path, ["name", "name"])
    try:
        app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
        app.thumbs.stop()
        note = app._date_disagreement_note()
        # لا EXIF في الصور المولَّدة: المقام صفر، والجملة تقول ذلك بدل «0 من 0»
        assert "لا خلاف يمكن قياسه" in note, note
    finally:
        library.close()


def test_correcting_a_date_invalidates_the_stored_count(
    tmp_path: Path, monkeypatch
) -> None:
    """رقم مخزَّن عن حال لم تبقَ: تصحيح تاريخ يجب أن يُعيد العدّ.

    بعد تصحيح أربعمئة تاريخ، تلميح يقول الرقم القديم يجعل المستخدم يظنّ
    التصحيح لم يقع.
    """
    from datetime import datetime

    library = make_library(tmp_path, ["name"])
    try:
        rel = "d/IMG_0001.jpg"
        library.conn.execute(
            "UPDATE items SET date = '2019-03-04 10:10:10', date_source = 'name'"
            " WHERE rel_path = ?",
            (rel,),
        )
        library.conn.commit()
        monkeypatch.setattr(
            core, "exif_taken_at", lambda path: datetime(2019, 3, 4, 20, 0)
        )
        assert library.count_date_disagreements() == (0, 1)

        # تاريخ مختلف: صار خلافاً، والعدّ المخزَّن يجب ألّا يقول غير ذلك.
        # والمصدر ``name`` صريحاً: الافتراضي صار ``user``، والمكتوب بيد
        # صاحبه لا يُعدّ خلافاً بين الاسم والصورة (test_date_source_readers).
        library.set_date(library.entries[rel], datetime(2015, 1, 1), True, "name")
        assert library.count_date_disagreements() == (1, 1)
    finally:
        library.close()
