"""قاعدة: إيقاف الاستيراد في منتصفه يُقاس على القرص، ووعدُ رسالته يُقاس.

`import_folder` يوقف بين ملف وملف. والسؤال الذي يُقاس هنا: بعد الإيقاف، هل في
Data ملفات بقدر ما يقول التقرير — لا ملف ثالث نصف منسوخ، ولا صفّ بلا ملف؟ ثم:
هل وعد الرسالة («أعد الاستيراد لإكمال الباقي، فالموجود يُتخطّى») صحيح؟
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

import main as app_module
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), color).save(path)
    return path


def library_at(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    return Library(root=root)


def source_folder(tmp_path: Path, count: int = 6) -> Path:
    source = tmp_path / "src" / "كثير"
    for index in range(count):
        make_image(source / f"{index}.jpg", (index * 20, 30, 60))
    return source


def test_stopping_leaves_exactly_the_files_it_reported(tmp_path: Path) -> None:
    source = source_folder(tmp_path)
    library = library_at(tmp_path)
    seen: list[int] = []
    try:
        report = library.import_folder(
            source,
            progress=lambda done, total, name: seen.append(done),
            should_stop=lambda: len(seen) >= 2,
        )
        assert report.cancelled is True
        assert report.added == 2, report

        on_disk = sorted(path.name for path in (tmp_path / "lib" / "Data").rglob("*.jpg"))
        assert len(on_disk) == 2, on_disk
        assert library.count("ok") == 2
        report_integrity = library.integrity_report()
        assert report_integrity.untracked == [], report_integrity.untracked
        assert report_integrity.missing == [], report_integrity.missing

        # والرسالة تصف الحالة: كم قُرئ من كم، وما العملة التالية.
        said = app_module.ImageLibraryApp._import_summary(report)
        assert "أُوقف الاستيراد بعد صورتين من 6" in said, said
        assert "أعد الاستيراد لإكمال الباقي" in said, said
    finally:
        library.close()


def test_the_promise_in_the_message_is_true(tmp_path: Path) -> None:
    """«فالموجود يُتخطّى»: الاستيراد الثاني يُكمل ولا يكرّر."""
    source = source_folder(tmp_path)
    library = library_at(tmp_path)
    seen: list[int] = []
    try:
        library.import_folder(
            source,
            progress=lambda done, total, name: seen.append(done),
            should_stop=lambda: len(seen) >= 2,
        )
        second = library.import_folder(source)

        assert second.added == 4, second
        assert second.skipped == 2, second
        on_disk = sorted(path.name for path in (tmp_path / "lib" / "Data").rglob("*.jpg"))
        assert len(on_disk) == 6, on_disk
        assert library.count("ok") == 6
    finally:
        library.close()
