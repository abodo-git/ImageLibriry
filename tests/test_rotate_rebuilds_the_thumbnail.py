"""قاعدة: تدوير صورة يظهر في مصغرتها وبطاقتها، لا في المصدَّر وحده.

بناء المصغرة كان يقرأ الصورة كما جاءت من الكاميرا ويطبّق اتجاه EXIF وحده،
بينما القص والتصدير يطبّقان الدوران والتسوية. فصورة دُوّرت تبقى في الشبكة
والتفاصيل كما كانت، ويظهر الدوران في الملف المصدَّر فقط - وهو العطل نفسه
الذي بلّغ عنه المستخدم في القصّ، في مسار آخر.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image

from core import Library


def photo(tmp_path: Path) -> tuple[Library, object]:
    path = tmp_path / "Data" / "d" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True)
    # غير متناظرة: الدوران يغيّر البكسلات، فالاختبار يقيس ما يدّعيه
    picture = Image.new("RGB", (160, 100), (30, 90, 160))
    picture.paste((240, 200, 40), (0, 0, 40, 20))
    picture.save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    entry = library.entries["d/2026-09-01_101010.jpg"]
    library.ensure_thumbnail(entry)
    return library, entry


def digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def test_rotating_a_photo_rebuilds_its_thumbnail(tmp_path: Path) -> None:
    library, entry = photo(tmp_path)
    try:
        before_thumb = digest(entry.thumb_path)
        before_card = digest(entry.card_thumb)
        before_fit = digest(library.fit_thumbnail(entry))

        library.rotate_entry(entry)

        assert digest(entry.thumb_path) != before_thumb, "المصغرة لم تتغيّر بالدوران"
        assert digest(entry.card_thumb) != before_card, "البطاقة لم تتغيّر بالدوران"
        assert digest(library.fit_thumbnail(entry)) != before_fit
        assert Image.open(entry.thumb_path).size == (100, 100)
    finally:
        library.close()


def test_the_thumbnail_follows_the_saved_rotation_after_reopening(
    tmp_path: Path,
) -> None:
    library, entry = photo(tmp_path)
    rel = entry.rel_path
    try:
        library.rotate_entry(entry)
        rotated_thumb = digest(entry.thumb_path)
    finally:
        library.close()

    reopened = Library(root=tmp_path, scan_now=False)
    try:
        again = reopened.entries[rel]
        reopened._drop_thumbs(rel, again)
        rebuilt = reopened.ensure_thumbnail(again)
        assert rebuilt is not None
        assert digest(rebuilt) == rotated_thumb, "البناء التالي نسي الدوران المحفوظ"
    finally:
        reopened.close()
