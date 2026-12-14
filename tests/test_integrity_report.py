"""قاعدة: الفهرس والقرص يُقارنان في الاتجاهين، والتقرير لا يصلح شيئاً.

عطلان في هذا المستودع جاءا من الاثنين يفترقان: مصغّرة لم تُعَد بعد التدوير،
وصورة نقلها فشل نصف نقلها فبقيت في مسار والفهرس في آخر. الفحص هنا يقول
الأعداد ويسمّي أوّلها، ولا يلمس شيئاً - لأن الإصلاح يحتاج قرار إنسان.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

import flet as ft
from PIL import Image

from core import Library


def _all_texts(control) -> list[ft.Text]:
    """كل نصوص عنصر وما تحته: السطر العلوي للصفّ يحمل الجزأين معاً."""
    found: list[ft.Text] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text):
            found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def library_with_photos(tmp_path: Path, count: int = 2) -> Library:
    for index in range(count):
        path = tmp_path / "Data" / "a" / f"2026-09-0{index + 1}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (30, 90, 160 + index)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def test_a_clean_library_reports_clean(tmp_path: Path) -> None:
    library = library_with_photos(tmp_path)
    try:
        report = library.integrity_report()
        assert report.clean is True
        assert report.rows == 2
        assert report.missing == []
        assert report.untracked == []
        assert report.missing_in_trash == []
        assert report.lost_folders == []
    finally:
        library.close()


def test_a_row_without_a_file_is_counted_and_left_alone(tmp_path: Path) -> None:
    """الصورة تُحذف من خارج البرنامج: الصفّ يبقى، والتقرير يقول أين الخلل."""
    library = library_with_photos(tmp_path)
    try:
        gone = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
        gone.unlink()
        rows_before = library.count("ok")

        report = library.integrity_report()

        assert report.missing == ["a/2026-09-01_101010.jpg"]
        assert report.clean is False
        assert report.untracked == []
        # ولا يُصلح: الصفّ ما زال هناك كما كان، والملف ما زال غائباً
        assert library.count("ok") == rows_before
        assert library.row("a/2026-09-01_101010.jpg") is not None
        assert not gone.exists()
    finally:
        library.close()


def test_a_file_without_a_row_is_counted_and_left_alone(tmp_path: Path) -> None:
    """ملف يُنسخ إلى Data بيد المستخدم: لا صفّ له، فلا تعديلات تُنسب إليه."""
    library = library_with_photos(tmp_path)
    try:
        stray = tmp_path / "Data" / "a" / "2026-09-09_101010.jpg"
        Image.new("RGB", (60, 40), (200, 30, 30)).save(stray)
        rows_before = library.count("ok")

        report = library.integrity_report()

        assert report.untracked == ["a/2026-09-09_101010.jpg"]
        assert report.clean is False
        assert report.missing == []
        assert library.count("ok") == rows_before
        assert stray.exists()
    finally:
        library.close()


def test_a_trashed_row_whose_file_is_gone_is_counted(tmp_path: Path) -> None:
    library = library_with_photos(tmp_path)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        trashed = library.trash(entry)
        trashed_rel = entry.rel_path
        assert trashed.exists()
        trashed.unlink()

        report = library.integrity_report()

        assert report.missing_in_trash == ["a/2026-09-01_101010.jpg"]
        assert report.clean is False
        assert library.row(trashed_rel)["status"] == "trashed"
    finally:
        library.close()


def test_a_file_the_library_does_not_track_is_not_counted(tmp_path: Path) -> None:
    """نسخة صدّرها المستخدم بيده ليست صورة تتتبّعها المكتبة."""
    library = library_with_photos(tmp_path)
    try:
        exported = tmp_path / "Data" / "a" / "2026-09-01_101010-edited.jpg"
        Image.new("RGB", (60, 40), (10, 10, 10)).save(exported)

        report = library.integrity_report()

        assert report.untracked == []
        assert report.clean is True
    finally:
        library.close()


def test_both_directions_are_counted_in_one_report(tmp_path: Path) -> None:
    """الحال الذي وُجد في مكتبة حقيقية: صفّ بلا ملف، وملف بلا صفّ، معاً."""
    library = library_with_photos(tmp_path)
    try:
        (tmp_path / "Data" / "a" / "2026-09-01_101010.jpg").unlink()
        stray = tmp_path / "Data" / "b" / "2026-09-09_101010.jpg"
        stray.parent.mkdir(parents=True)
        Image.new("RGB", (60, 40), (200, 30, 30)).save(stray)

        report = library.integrity_report()

        assert report.missing == ["a/2026-09-01_101010.jpg"]
        assert report.untracked == ["b/2026-09-09_101010.jpg"]
        assert report.rows == 2
        assert report.clean is False
    finally:
        library.close()


# ---------------------------------------------------------------------------
# المكان الذي يشغّله منه صاحب المكتبة
# ---------------------------------------------------------------------------


def holds_control(root, target) -> bool:
    """هل هذا العنصر نفسه داخل الشجرة؟ (العنوان داخل الزر لا عليه)"""
    stack = [root]
    while stack:
        node = stack.pop()
        if node is target:
            return True
        for attr in ("actions", "content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return False


def dialog_values(root) -> list[str]:
    """كل النصوص الظاهرة في شجرة عناصر الحوار."""
    found: list[str] = []
    stack = [root]
    while stack:
        node = stack.pop()
        value = getattr(node, "value", None)
        if isinstance(value, str):
            found.append(value)
        text = getattr(node, "text", None)
        if isinstance(text, str):
            found.append(text)
        for attr in ("actions", "content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def test_the_settings_dialog_runs_the_check_and_says_what_it_found(
    tmp_path: Path, monkeypatch
) -> None:
    import flet as ft
    from test_back_to_your_place import FakePage

    import main as app_module

    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with_photos(tmp_path)
    (tmp_path / "Data" / "a" / "2026-09-01_101010.jpg").unlink()
    stray = tmp_path / "Data" / "b" / "2026-09-09_101010.jpg"
    stray.parent.mkdir(parents=True)
    Image.new("RGB", (60, 40), (200, 30, 30)).save(stray)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        app.open_library_dialog()
        shown = dialog_values(page.dialogs[-1])
        _status, button, _rebuild = app._integrity_controls
        assert holds_control(page.dialogs[-1], button), "زر الفحص ليس في الحوار"
        assert any("في الاتجاهين" in text for text in shown), "الفحص بلا شرح"

        app._start_integrity(None)
        app._integrity_thread.join(timeout=10)
        status, start, _rebuild = app._integrity_controls
        said = status.value
        # السطر فوق الأسطر يقول العدد ولا يكرّر ما تحته (قرار 23:39): التفاصيل
        # في الأسطر وحدها، والأسماء فيها لا في السطر العلوي.
        assert said == "أمران يحتاجان نظرتك", said
        rows = [
            text.value
            for control in app._integrity_rows_box.controls
            for text in _all_texts(control)
        ]
        assert any("بلا ملف" in text for text in rows), rows
        assert any("بلا صفّ" in text for text in rows), rows
        assert any("a/2026-09-01_101010.jpg" in text for text in rows), rows
        assert start.disabled is False
        assert not any(ch in said for ch in "٠١٢٣٤٥٦٧٨٩"), said
    finally:
        library.close()


def test_a_missing_thumbnail_is_counted_and_left_alone(tmp_path: Path) -> None:
    """صورة سليمة بلا مصغرة: الشبكة تعرض فراغاً، ولا شيء يقول لماذا."""
    library = library_with_photos(tmp_path, count=1)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        thumb = entry.thumb_path
        assert thumb is not None and thumb.exists()
        thumb.unlink()

        report = library.integrity_report()

        assert report.no_thumbnail == ["a/2026-09-01_101010.jpg"]
        assert report.clean is False
        assert not thumb.exists(), "أُعيد بناء المصغرة والفحص لا يصلح"
    finally:
        library.close()


def test_a_thumbnail_older_than_its_photo_is_counted(tmp_path: Path) -> None:
    """الصورة تغيّرت من خارج البرنامج والمصغرة ما زالت تصف ما كان."""
    library = library_with_photos(tmp_path, count=1)
    try:
        path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
        entry = library.entries["a/2026-09-01_101010.jpg"]
        thumb = entry.thumb_path
        assert thumb is not None
        stamp = thumb.stat().st_mtime + 2
        os.utime(path, (stamp, stamp))

        report = library.integrity_report()

        assert report.stale_derived == ["a/2026-09-01_101010.jpg"]
        assert report.clean is False
    finally:
        library.close()


def test_a_thumbnail_built_with_old_settings_is_counted(tmp_path: Path) -> None:
    """عطل التدوير نفسه: المصغرة موجودة وتبدو سليمة وتصف حالة قديمة."""
    library = library_with_photos(tmp_path, count=1)
    try:
        rel = "a/2026-09-01_101010.jpg"
        assert library.integrity_report().clean is True
        # الإعداد تغيّر في الفهرس ولم تُبنَ المصغرة من جديد
        library.conn.execute("UPDATE items SET rotate = 1 WHERE rel_path = ?", (rel,))
        library.conn.commit()

        report = library.integrity_report()

        assert report.stale_settings == [rel]
        assert report.clean is False
        assert report.no_thumbnail == []
    finally:
        library.close()


def test_an_unmeasured_thumbnail_is_not_a_clean_one(tmp_path: Path) -> None:
    """بصمة NULL تعني «لم تُقس» لا «سليم»: أول فحص لا يعطي درجة كاملة لما لم يرَه."""
    library = library_with_photos(tmp_path, count=1)
    try:
        rel = "a/2026-09-01_101010.jpg"
        library.conn.execute("UPDATE items SET thumb_stamp = NULL WHERE rel_path = ?", (rel,))
        library.conn.commit()

        report = library.integrity_report()

        assert report.unmeasured == [rel]
        assert report.clean is False
        assert report.stale_settings == []
    finally:
        library.close()


def test_the_rebuild_action_measures_what_was_never_measured(tmp_path: Path) -> None:
    """الإجراء الذي يجعله صاحب المكتبة: يقيس ما لم يُقس، ولا يكتب هو البصمة."""
    library = library_with_photos(tmp_path, count=2)
    try:
        rel = "a/2026-09-01_101010.jpg"
        library.conn.execute("UPDATE items SET thumb_stamp = NULL WHERE rel_path = ?", (rel,))
        library.conn.commit()
        assert library.integrity_report().unmeasured == [rel]

        entry = library.entries[rel]
        assert library.rebuild_thumbnail(entry) is True

        after = library.integrity_report()
        assert after.unmeasured == []
        assert after.clean is True
        assert entry.thumb_path is not None and entry.thumb_path.exists()
    finally:
        library.close()


def test_a_failed_rebuild_leaves_the_old_thumbnail_in_place(
    tmp_path: Path, monkeypatch
) -> None:
    """إجراء يُصلح لا يجوز أن يترك المكتبة أسوأ مما وجدها."""
    library = library_with_photos(tmp_path, count=1)
    try:
        rel = "a/2026-09-01_101010.jpg"
        entry = library.entries[rel]
        before = entry.thumb_path
        assert before is not None and before.exists()
        bytes_before = before.read_bytes()

        def refuse(*_args, **_kwargs):
            raise OSError(errno.ENOSPC, "القرص ممتلئ")

        monkeypatch.setattr(Library, "ensure_thumbnail", refuse)
        assert library.rebuild_thumbnail(entry) is False

        assert before.exists(), "المصغرة القديمة اختفت بسبب إجراء إصلاح"
        assert before.read_bytes() == bytes_before
        assert entry.thumb_path == before
    finally:
        library.close()


def test_an_interrupted_rebuild_is_counted_and_heals_on_the_next_one(
    tmp_path: Path, monkeypatch
) -> None:
    """بقايا إعادة بناء انقطعت: القديمة منحّاة، والجديدة لم تُبنَ قط."""
    library = library_with_photos(tmp_path, count=1)
    try:
        rel = "a/2026-09-01_101010.jpg"
        entry = library.entries[rel]
        thumb = entry.thumb_path
        assert thumb is not None and thumb.exists()
        bytes_before = thumb.read_bytes()
        # الانقطاع نفسه: الملف القديم في مكان البقية، والمسار الذي يعرفه
        # الفهرس خالٍ، فالصورة تُقرأ على أنها بلا مصغرة.
        backup = thumb.with_name(thumb.name + ".rebuild")
        thumb.replace(backup)

        report = library.integrity_report()
        assert report.orphan_backups == [rel]
        assert rel in report.no_thumbnail
        assert report.clean is False

        # وإعادة البناء تستعيد البقية بدل أن تتجاهلها: لو فشل البناء بقيت
        # الصورة بمصغرتها القديمة، لا بلا مصغرة.
        def refuse(*_args, **_kwargs):
            raise OSError(errno.ENOSPC, "القرص ممتلئ")

        monkeypatch.setattr(Library, "ensure_thumbnail", refuse)
        assert library.rebuild_thumbnail(entry) is False

        assert thumb.exists() and thumb.read_bytes() == bytes_before
        assert not backup.exists(), "بقية إعادة بناء بقيت على القرص بعد الشفاء"
        assert library.integrity_report().orphan_backups == []
    finally:
        library.close()


def test_a_rebuild_clears_a_leftover_beside_a_live_thumbnail(tmp_path: Path) -> None:
    """بقية بجانب مصغرة قائمة تُعدّ، وتزول بإعادة البناء التالية."""
    library = library_with_photos(tmp_path, count=1)
    try:
        entry = library.entries["a/2026-09-01_101010.jpg"]
        thumb = entry.thumb_path
        assert thumb is not None and thumb.exists()
        backup = thumb.with_name(thumb.name + ".rebuild")
        backup.write_bytes(b"x")

        assert library.integrity_report().orphan_backups == [entry.rel_path]

        assert library.rebuild_thumbnail(entry) is True
        assert thumb.exists()
        assert not backup.exists()
        assert library.integrity_report().orphan_backups == []
    finally:
        library.close()
