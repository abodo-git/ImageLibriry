"""القصّ يجب أن يظهر في القائمة كما هو: المصغرة الكاملة تتبع القصّ واسمها يتبعه.

البلاغ: بعد إتمام القصّ لا تتغيّر الصورة في القائمة، لا بالزر العلوي ولا
بإعادة التشغيل، مع ظهور إشعار النجاح. السبب أن ما يُعرض في القائمة هو المصغرة
الكاملة، وكانت تُبنى مرة واحدة باسم ثابت، فلا تُبنى بعد القصّ ولا يتغيّر
مصدرها فيخزّنها Flet.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from PIL import Image

from core import Library


@pytest.fixture()
def library(tmp_path: Path):
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1200, 800))
    for x in range(0, 1200, 40):
        for y in range(0, 800, 40):
            image.paste((x % 255, y % 255, 120), (x, y, x + 40, y + 40))
    image.save(tmp_path / "Data" / "big.jpg", quality=92)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(10):
        pass
    entry = next(iter(lib.entries.values()))
    lib.ensure_fit_thumbnail(entry)
    yield lib, entry
    lib.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_the_fit_thumbnail_changes_after_a_crop(library) -> None:
    """المصغرة الكاملة تُبنى من القصّ الجديد، فبايتاتها تتغيّر."""
    lib, entry = library
    before = lib.fit_thumbnail(entry)
    assert before is not None
    digest_before = _digest(before)

    lib.make_thumbnail(entry, (0.10, 0.10, 0.60, 0.60))

    after = lib.fit_thumbnail(entry)
    assert after is not None
    assert _digest(after) != digest_before
    with Image.open(after) as picture:
        width, height = picture.size
    # القصّ 0.5 x 0.5 من صورة 1200x800 = 600x400، ونسبتها 1.5
    assert round(width / height, 2) == 1.5


def test_the_fit_view_name_carries_its_content(library) -> None:
    """اسم ملف العرض يحمل بصمة محتواه: مصدر جديد في Flet، فلا صورة قديمة."""
    lib, entry = library
    before = str(lib.fit_thumbnail(entry))
    lib.make_thumbnail(entry, (0.10, 0.10, 0.60, 0.60))
    after = str(lib.fit_thumbnail(entry))
    assert after != before


def test_one_fit_file_per_photo_and_the_old_one_is_gone(library) -> None:
    """ملف واحد للمصغرة الكاملة، باسم يحمل بصمته: لا اسم ثابت يخدم بايتات قديمة."""
    lib, entry = library
    before = lib.fit_thumbnail(entry)
    assert before is not None
    lib.make_thumbnail(entry, (0.10, 0.10, 0.60, 0.60))
    after = lib.fit_thumbnail(entry)
    assert after is not None and after != before
    assert not before.exists(), "ملف العرض القديم بقي على القرص"
    files = [
        path
        for path in after.parent.iterdir()
        if path.is_file() and ".fit" in path.name
    ]
    assert files == [after], f"أكثر من ملف للمصغرة الكاملة: {files}"


def test_the_crop_survives_a_restart_and_the_view_points_at_it(library) -> None:
    """بعد إعادة التشغيل: الفهرس يعرف ملف العرض، وهو مبنيّ من القصّ."""
    lib, entry = library
    lib.make_thumbnail(entry, (0.10, 0.10, 0.60, 0.60))
    path_after_crop = lib.fit_thumbnail(entry)
    root = lib.root
    lib.close()

    again = Library(root=root, scan_now=True)
    try:
        fresh = next(iter(again.entries.values()))
        shown = again.fit_thumbnail(fresh)
        assert shown is not None and shown.exists()
        assert _digest(shown) == _digest(path_after_crop)
        with Image.open(shown) as picture:
            width, height = picture.size
        assert round(width / height, 2) == 1.5
    finally:
        again.close()
