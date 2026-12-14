"""قاعدة: زرّا الإعدادات اللذان يمسّان المكتبة يُقاسان على القرص، ويقولان سببهما.

«إعادة بناء المصغرات» و«إعادة القراءة من القرص» كان مسارهما في النواة مقيسًا
والزرّ نفسه لا: لا اختبار يضغطه. والأسوأ في الأول أن فشل صورة كان يُبتلع بصمت،
فتقرأ الشاشة «أُعيد بناء 1» بلا اسم ولا سبب.

كل تأكيد هنا على شيء خارج المتغيّر: ملف مصغّرة موجود أو غائب على القرص، صفّ
ظهر أو صار مفقوداً، أو جملة تحمل اسم الصورة وسببها.
"""

from __future__ import annotations

import errno
from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library


def library_with_photos(tmp_path: Path, count: int = 2) -> Library:
    root = tmp_path / "lib"
    for index in range(count):
        path = root / "Data" / "a" / f"2026-09-0{index + 1}_101010.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (30, 90, 160 + index)).save(path)
    library = Library(root=root, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def build(library: Library, monkeypatch) -> tuple[object, FakePage]:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.open_library_dialog()  # يُنشئ أزرار السلامة
    return app, page


def run_integrity(app) -> None:
    """الفحص أولاً: الزرّ يظهر بما يقوله الفحص، لا بما يظنّه."""
    app._start_integrity(None)
    app._integrity_thread.join(timeout=20)


def test_the_rebuild_button_builds_the_thumbnails_on_disk(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with_photos(tmp_path)
    try:
        thumbs = [entry.thumb_path for entry in library.all_entries()]
        assert len(thumbs) == 2 and all(path is not None and path.exists() for path in thumbs)
        for path in thumbs:
            path.unlink()

        app, _page = build(library, monkeypatch)
        run_integrity(app)
        status, _start, rebuild = app._integrity_controls
        assert rebuild.visible is True, "صورتان بلا مصغرة والزرّ مخفي"

        app._start_rebuild(None)
        app._rebuild_thread.join(timeout=20)

        assert all(path.exists() for path in thumbs), (
            "قيل «أُعيد بناء» وملفات المصغّرات غائبة عن القرص"
        )
        assert "أُعيد بناء" in status.value, status.value
        assert "صورتان" in status.value, status.value
        assert rebuild.visible is False, "بقي الزرّ معروضاً بعد أن اكتمل البناء"
    finally:
        library.close()


def test_a_rebuild_that_fails_names_the_photo_and_the_reason(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with_photos(tmp_path)
    try:
        entries = library.all_entries()
        victim = entries[0]
        thumbs = [entry.thumb_path for entry in entries]
        for path in thumbs:
            path.unlink()

        real = library.rebuild_thumbnail

        def flaky(entry):
            if entry.rel_path == victim.rel_path:
                # الباني نفسه هو من يسجّل السبب، فيُقرأ من سجلّه لا يُكتب ثانية.
                library.record_thumb_failure(
                    entry.rel_path, "PermissionError: [Errno 13] Permission denied"
                )
                return False
            return real(entry)

        monkeypatch.setattr(library, "rebuild_thumbnail", flaky)
        app, _page = build(library, monkeypatch)
        run_integrity(app)
        status, _start, _rebuild = app._integrity_controls

        app._start_rebuild(None)
        app._rebuild_thread.join(timeout=20)

        said = status.value
        assert "تعذّر" in said, said
        assert Path(victim.rel_path).name in said, f"الفاشلة لم تُسمَّ: {said}"
        assert "صلاحية" in said, f"السبب لم يُقل: {said}"
        # والفشل لم يوقف الباقي: مصغّرة الصورة الأخرى بُنيت.
        assert thumbs[1].exists(), "فشل صورة أوقف بناء الباقي"
    finally:
        library.close()


def test_the_rescan_button_finds_a_file_added_outside_the_program(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with_photos(tmp_path, count=1)
    try:
        app, page = build(library, monkeypatch)
        stray = tmp_path / "lib" / "Data" / "b" / "2026-09-09_101010.jpg"
        stray.parent.mkdir(parents=True)
        Image.new("RGB", (60, 40), (200, 30, 30)).save(stray)
        assert library.row("b/2026-09-09_101010.jpg") is None

        app._rescan_from_disk(None)  # صفحة بلا خيوط: يجري في المكان

        assert library.row("b/2026-09-09_101010.jpg") is not None, (
            "الملف على القرص ولم يدخل الفهرس بعد إعادة القراءة"
        )
        assert library.count("ok") == 2
        said = page.dialogs[-1].content.value
        # الوصل تغيّر: السطر صار جملة واحدة تبدأ بالعدد المقروء، فصار
        # «وأُضيفت». المقيس أن الإضافة تُقال، لا حرف الواو.
        assert "أُضيفت" in said, said
        assert "قُرئت" in said, said
    finally:
        library.close()


def test_the_rescan_button_notices_a_file_that_disappeared(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with_photos(tmp_path, count=1)
    try:
        app, _page = build(library, monkeypatch)
        gone = tmp_path / "lib" / "Data" / "a" / "2026-09-01_101010.jpg"
        rel_path = "a/2026-09-01_101010.jpg"
        gone.unlink()

        app._rescan_from_disk(None)

        assert library.row(rel_path)["status"] == "missing", (
            "الصورة اختفت من القرص وبقيت في المكتبة كأنها موجودة"
        )
    finally:
        library.close()


def test_a_rescan_that_fails_carries_the_reason(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with_photos(tmp_path, count=1)
    try:
        app, page = build(library, monkeypatch)

        def refuse(**kwargs):
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(library, "rescan_from_disk", refuse)
        before = library.count("ok")

        app._rescan_from_disk(None)

        said = page.dialogs[-1].content.value
        assert "صلاحية" in said, said
        assert library.count("ok") == before, "تغيّر الفهرس رغم أن القراءة فشلت"
    finally:
        library.close()
