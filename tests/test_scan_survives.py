"""الفحص لا يُسقط مكتبة من أجل صورة، ولا يقول «اختفى» عن مجلد لم يُقرأ.

حالتان من عائلة واحدة: دفعة تتوقف، وتخطٍّ لا يقول شيئاً.
- صورة تعذّرت قراءتها كانت تُسقط الفحص كله: خطأ واحد في قراءة EXIF أو في
  كتابة يعني أن المستخدم لا يرى بقية صوره الأربعة آلاف.
- مجلد موجود لا يُقرأ (صلاحية مسحوبة مثلاً) كان يُقال عنه «اختفى مجلد»،
  وصوره تُعلَن مفقودة، فيظنّ المستخدم أنها ضاعت.
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image

import core
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def test_one_photo_that_cannot_be_read_does_not_stop_the_scan(
    tmp_path: Path, monkeypatch
) -> None:
    """خطأ غير متوقع في صورة واحدة: تُسمّى ويُقال سببها، والباقي يُفهرس."""
    make_image(tmp_path / "Data" / "a" / "one.jpg")
    make_image(tmp_path / "Data" / "a" / "two.jpg", (200, 40, 40))
    make_image(tmp_path / "Data" / "a" / "three.jpg", (40, 200, 40))
    library = Library(root=tmp_path)
    assert library.count("ok") == 3

    victim = (tmp_path / "Data" / "a" / "two.jpg").resolve()
    real = core.exif_taken_at
    hits = {"count": 0}

    def exif_that_breaks(path):
        if Path(path).resolve() == victim:
            hits["count"] += 1
            raise RuntimeError("عطل من مكتبة الصور")
        return real(path)

    monkeypatch.setattr(core, "exif_taken_at", exif_that_breaks)
    # نبدأ من مكتبة فارغة من السجلات: تُحذف الصفوف من الفهرس ليمشي عليها الفحص.
    # (كانت ``forget``؛ حُذفت في القرار 64 لأن البرنامج لا يناديها.)
    library.conn.execute("DELETE FROM items")
    library.conn.commit()
    library.entries.clear()
    assert library.count("ok") == 0

    report = library.rescan_from_disk()

    # دليل أن الحقن وقع: لولا هذا لكان الاختبار يمرّ على حقن ميت.
    assert hits["count"] == 1, hits
    assert report.failed == 1, report
    assert report.failure_name.endswith("two.jpg"), report.failure_name
    assert report.failure, "الفشل بلا سبب لا يقول للمستخدم شيئاً"
    # والباقي فُهرس: صورة واحدة لا تُسقط فحص المكتبة.
    assert sorted(entry.name for entry in library.all_entries()) == ["one", "three"]
    assert "two" in report.trouble
    library.close()


def test_a_folder_that_cannot_be_read_is_named_and_its_photos_are_not_missing(
    tmp_path: Path, monkeypatch
) -> None:
    """مجلد قائم لا يُقرأ: يُسمّى على الشاشة، وصوره تبقى كما هي، لا مفقودة."""
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    make_image(tmp_path / "Data" / "b" / "2026-01-02_101010.jpg", (90, 10, 10))
    library = Library(root=tmp_path)
    assert library.count("ok") == 2

    target = (tmp_path / "Data" / "a").resolve()
    real_scandir = os.scandir
    hits = {"count": 0}

    def refused(path):
        if Path(path).resolve() == target:
            hits["count"] += 1
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(core.os, "scandir", refused)
    report = library.rescan_from_disk()

    assert hits["count"] == 1, hits
    assert report.unreadable_dirs == ["a"], report.unreadable_dirs
    assert report.lost_dirs == [], "مجلد قائم ليس مجلداً اختفى"
    assert report.trouble, "تخطٍّ بلا كلمة"
    assert "لم يُقرأ" in report.trouble, report.trouble
    # الكلمات التي وافق عليها Main، بحروفها.
    assert "فلم تُفحص صوره ولم تُعلن مفقودة" in report.trouble, report.trouble
    assert "تأكّد من صلاحيات القراءة ثم أعد الفحص" in report.trouble, report.trouble
    assert "اختفى مجلد" not in report.trouble, report.trouble
    assert "a" in report.trouble
    # صور المجلد الذي لم يُقرأ لم تُفحص، فلا تُعلَن مفقودة.
    assert library.count("missing") == 0, "أُعلنت صور مجلد لم يُقرأ مفقودة"
    assert library.count("ok") == 2
    library.close()


def test_three_failing_photos_are_one_line_with_the_count(
    tmp_path: Path, monkeypatch
) -> None:
    """سطر واحد لكل فحص لا سطر لكل صورة: العدد، واسم أولها، وسببها مرة واحدة."""
    for name, color in (("one", (10, 20, 30)), ("two", (200, 40, 40)), ("three", (40, 200, 40))):
        make_image(tmp_path / "Data" / "a" / f"{name}.jpg", color)
    library = Library(root=tmp_path)
    # كما في الفحص السابق: فهرس فارغ من السجلات، لا ``forget`` (قرار 64).
    library.conn.execute("DELETE FROM items")
    library.conn.commit()
    library.entries.clear()

    hits = {"count": 0}

    def exif_that_breaks(path):
        hits["count"] += 1
        raise RuntimeError("عطل من مكتبة الصور")

    monkeypatch.setattr(core, "exif_taken_at", exif_that_breaks)
    report = library.rescan_from_disk()

    assert hits["count"] == 3, hits
    assert report.failed == 3
    assert report.trouble.count("تعذّرت قراءة") == 1, "سطر لكل صورة بدل سطر لكل فحص"
    assert "3 صور" in report.trouble, report.trouble
    assert report.failure_name, report.failure_name
    library.close()


def _scandir_that_refuses_one_entry(victim: Path, error: OSError):
    """scandir يرفض فحص عنصر واحد (is_file) ويعيد الباقي كما هو."""
    real_scandir = os.scandir
    hits = {"count": 0}

    class Entry:
        def __init__(self, entry):
            self._entry = entry

        def __getattr__(self, name):
            return getattr(self._entry, name)

        def is_file(self, follow_symlinks=True):
            if Path(self.path).resolve() == victim:
                hits["count"] += 1
                raise error
            return self._entry.is_file(follow_symlinks=follow_symlinks)

    class Listing:
        def __init__(self, listing):
            self._listing = listing

        def __iter__(self):
            return (Entry(entry) for entry in self._listing)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def scandir(path):
        listing = real_scandir(path)
        if Path(path).resolve() == victim.parent.resolve():
            return Listing(listing)
        return listing

    return scandir, hits


def test_an_entry_that_cannot_be_checked_is_named_and_stays_in_the_library(
    tmp_path: Path, monkeypatch
) -> None:
    """عنصر قائم تعذّر فحصه: يُسمّى، ويبقى على حاله، ولا يُعلَن مفقوداً."""
    make_image(tmp_path / "Data" / "a" / "one.jpg")
    make_image(tmp_path / "Data" / "a" / "two.jpg", (200, 40, 40))
    library = Library(root=tmp_path)
    assert library.count("ok") == 2

    victim = (tmp_path / "Data" / "a" / "two.jpg").resolve()
    scandir, hits = _scandir_that_refuses_one_entry(
        victim, PermissionError(13, "Permission denied", str(victim))
    )
    monkeypatch.setattr(core.os, "scandir", scandir)
    report = library.rescan_from_disk()

    assert hits["count"] == 1, hits
    assert report.unreadable_entries == ["a/two.jpg"], report.unreadable_entries
    # القاعدة: لا يُعلَن شيء مفقوداً إلا إذا نُظر إليه ولم يوجد.
    assert library.count("missing") == 0, "أُعلن مفقوداً عنصر لم يُفحص"
    assert library.count("ok") == 2
    # والكلمات التي وافق عليها Main، بحروفها، في سطر واحد.
    assert "تعذّر فحص ملف واحد أثناء سرد المكتبة" in report.trouble, report.trouble
    assert "فبقي على حاله ولم يُعلن مفقوداً" in report.trouble, report.trouble
    assert "تأكّد من صلاحيات القراءة ثم أعد الفحص" in report.trouble, report.trouble
    assert "a/two.jpg" in report.trouble
    assert report.trouble.count("تعذّر فحص") == 1
    library.close()


def test_an_entry_that_really_vanished_is_still_marked_missing(
    tmp_path: Path, monkeypatch
) -> None:
    """الاختفاء الحقيقي (ENOENT) يبقى كما هو: يُعلَّم مفقوداً، بلا سطر تخطٍّ."""
    make_image(tmp_path / "Data" / "a" / "one.jpg")
    make_image(tmp_path / "Data" / "a" / "two.jpg", (200, 40, 40))
    library = Library(root=tmp_path)
    assert library.count("ok") == 2

    victim = (tmp_path / "Data" / "a" / "two.jpg").resolve()
    scandir, hits = _scandir_that_refuses_one_entry(
        victim, FileNotFoundError(2, "No such file or directory", str(victim))
    )
    monkeypatch.setattr(core.os, "scandir", scandir)
    report = library.rescan_from_disk()

    assert hits["count"] == 1, hits
    assert report.unreadable_entries == []
    assert library.count("missing") == 1
    assert library.count("ok") == 1
    assert "تعذّر فحص" not in report.trouble, report.trouble
    library.close()


def _app_with_page(tmp_path: Path):
    from test_ui_flows import FakePage

    import main as app_module

    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return instance, page, library


def test_a_partial_refresh_never_says_no_new_photos(
    tmp_path: Path, monkeypatch
) -> None:
    """مجلد لم يُقرأ: لا يُقال «لا صور جديدة»، ويُقال إن المكتبة لم تُفحص كلها."""
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    instance, page, library = _app_with_page(tmp_path)
    hits = {"count": 0}
    real_scandir = os.scandir

    def refuse_folder(path):
        if Path(path).resolve() == (tmp_path / "Data" / "a").resolve():
            hits["count"] += 1
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(core.os, "scandir", refuse_folder)
    try:
        instance._on_refresh(None)
        said = page.dialogs[-1].content.value
        assert hits["count"] >= 1, hits
        assert "لم تُفحص المكتبة كلها" in said, said
        assert "لا صور جديدة" not in said, said
        assert "لم يُقرأ" in said, said
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_partial_refresh_qualifies_the_added_count(
    tmp_path: Path, monkeypatch
) -> None:
    """العدد يُقال مع تأهيله: أُضيفت صور، ولم تُفحص المكتبة كلها."""
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    instance, page, library = _app_with_page(tmp_path)
    make_image(tmp_path / "Data" / "b" / "2026-01-02_101010.jpg", (200, 40, 40))
    hits = {"count": 0}
    real_scandir = os.scandir

    def refuse_folder(path):
        if Path(path).resolve() == (tmp_path / "Data" / "a").resolve():
            hits["count"] += 1
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(core.os, "scandir", refuse_folder)
    try:
        instance._on_refresh(None)
        said = page.dialogs[-1].content.value
        assert hits["count"] >= 1, hits
        assert "أُضيفت" in said, said
        assert "لم تُفحص المكتبة كلها" in said, said
    finally:
        instance.thumbs.stop()
        library.close()
