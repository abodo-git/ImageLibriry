"""الفحص حين يتحرك القرص تحته: مجلد يختفي، وملف يختفي بين السرد والقراءة.

القرص ليس ثابتاً أثناء الفحص: المستخدم يحذف مجلداً أو ينقله من Explorer، وبرنامج
مزامنة ينقل ملفاً. الفحص يجب أن يُكمل ما يستطيعه ويقول ما تُخطّي، لا أن يُسقط
المكتبة كلها من أجل مجلد واحد، ولا أن يدخل سجلاً لصورة لم تعد موجودة.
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


def test_a_folder_that_vanishes_mid_scan_is_skipped_not_fatal(
    tmp_path: Path, monkeypatch
) -> None:
    """مجلد اختفى في الأثناء: فرعه يُتخطّى، والمجلد الآخر يُفهرس كالمعتاد."""
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    make_image(tmp_path / "Data" / "b" / "2026-01-02_101010.jpg", color=(90, 10, 10))
    library = Library(root=tmp_path)
    assert library.count("ok") == 2

    target = (tmp_path / "Data" / "a").resolve()
    real_scandir = os.scandir

    def flaky(path):
        if Path(path).resolve() == target:
            raise FileNotFoundError(2, "No such file or directory", str(path))
        return real_scandir(path)

    monkeypatch.setattr(core.os, "scandir", flaky)
    report = library.rescan_from_disk()

    assert report.lost_dirs == ["a"]
    assert report.checked == 1
    # صور المجلد الذاهب صارت مفقودة فعلاً، لا مخفية ولا محذوفة من الفهرس:
    # تعود وحدها إن عاد المجلد.
    assert library.count("ok") == 1
    assert library.count("missing") == 1
    assert report.trouble.startswith("اختفى مجلد")
    notice = [item for item in library.notices if "اختفى مجلد" in item]
    assert notice, library.notices
    assert "a" in notice[0]
    library.close()


def test_a_photo_that_vanishes_between_walk_and_read_leaves_no_phantom_row(
    tmp_path: Path, monkeypatch
) -> None:
    """ملف اختفى بين السرد والقراءة: يُعدّ ويُتخطّى، ولا سجل لصورة غير موجودة."""
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    library = Library(root=tmp_path)
    assert library.count("ok") == 1

    second = make_image(
        tmp_path / "Data" / "a" / "2026-01-02_101010.jpg", color=(200, 40, 40)
    )
    victim = second.resolve()
    real_hash = core.file_hash

    def flaky(path):
        if Path(path).resolve() == victim:
            raise FileNotFoundError(2, "No such file or directory", str(path))
        return real_hash(path)

    monkeypatch.setattr(core, "file_hash", flaky)
    report = library.rescan_from_disk()

    assert report.vanished == 1
    assert library.row("a/2026-01-02_101010.jpg") is None
    assert library.count("ok") == 1
    assert any("اختفى ملف واحد" in item for item in library.notices)
    assert report.trouble.startswith("اختفى ملف واحد")
    library.close()
