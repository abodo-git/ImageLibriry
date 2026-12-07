"""تفريغ السلة: يتقدّم، ويقبل الإيقاف، ولا يترك صورة نصف محذوفة.

الإفراغ هو الفعل الوحيد الذي لا رجعة فيه. كان يمشي على خيط الرسم بلا تقدّم
ولا إيقاف، فمئات الصور تعني نافذة متجمدة أثناء حذف نهائي. الإيقاف هنا آمن
لأن كل صورة تُحذف وحدها: ما بقي في السلة يبقى سليماً وقابلاً للاستعادة.
"""

from __future__ import annotations

import errno
from pathlib import Path

from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (30, 20), color).save(path)
    return path


def four_trashed(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    for index in range(4):
        make_image(
            root / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg",
            color=(index * 40, 20, 30),
        )
    library = Library(root=root)
    for entry in library.all_entries():
        library.trash(entry)
    assert len(library.trashed_entries()) == 4
    return library


def test_stopping_the_empty_keeps_the_rest_in_the_trash(tmp_path: Path) -> None:
    library = four_trashed(tmp_path)
    seen = {"n": 0}

    def progress(done: int, total: int, label: str) -> None:
        seen["n"] += 1

    def should_stop() -> bool:
        return seen["n"] >= 2

    report = library.empty_trash(progress=progress, should_stop=should_stop)

    assert report.planned == 4
    assert report.deleted == 2
    assert report.cancelled is True
    remaining = library.trashed_entries()
    assert len(remaining) == 2
    # الباقي ما زال ملفاً في السلة، ويُستعاد
    for entry in remaining:
        restored = library.restore_from_trash(entry)
        assert Path(restored.path).exists()
    library.close()


def test_a_failure_names_the_photo_and_leaves_the_rest_alone(
    tmp_path: Path, monkeypatch
) -> None:
    library = four_trashed(tmp_path)
    victim = library.trashed_entries()[1]
    real_purge = library.purge

    def flaky(entry):
        if entry.rel_path == victim.rel_path:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_purge(entry)

    monkeypatch.setattr(library, "purge", flaky)
    report = library.empty_trash()

    assert report.deleted == 3
    assert report.failed == 1
    assert report.failure_name == victim.name
    assert report.failure == "القرص ممتلئ، فلا مساحة لنسخ الصور"
    assert len(library.trashed_entries()) == 1
    library.close()
