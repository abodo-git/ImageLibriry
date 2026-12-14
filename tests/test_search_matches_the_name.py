"""البحث يجد ما في الاسم، ولا يجد ما في أجزاء الثانية من الطابع الزمني.

الرقم في اسم الصورة يُبحث عنه، والتاريخ يُبحث كما يُعرض (إلى الدقيقة). أما
أجزاء الثانية في العمود المخزَّن فليست شيئاً يراه أحد ولا يقصده أحد: قيس أن
بحث «3» في مكتبة عشر صور يطابق ثمانياً، لأن «…844178» فيها 3.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library

NAMES = ("قطة", "قطة2", "قطة 3", "بحر.الساحل")


def library_with(tmp_path: Path) -> Library:
    for name in NAMES:
        path = tmp_path / "Data" / "a" / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 30), (10, 20, 30)).save(path)
    library = Library(root=tmp_path, scan_now=True)
    library.ensure_search_index()
    return library


def names_for(library: Library, query: str) -> list[str]:
    return sorted(entry.name for entry in library.search(query))


def test_the_seconds_fraction_is_not_searchable(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    try:
        stored = library.conn.execute("SELECT date FROM items LIMIT 1").fetchone()["date"]
        fraction = stored.split(".")[-1]
        assert fraction, stored
        # محرفان: المسار النصّي. كان يطابق الصور كلها بأجزاء الثانية.
        assert names_for(library, fraction[:2]) == [], (
            f"بحث {fraction[:2]!r} يطابق أجزاء الثانية"
        )
    finally:
        library.close()


def test_the_name_still_matches_in_every_spelling(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    try:
        assert names_for(library, "قطة") == ["قطة", "قطة 3", "قطة2"]
        assert names_for(library, "قطة2") == ["قطة2"]
        assert names_for(library, "بح") == ["بحر.الساحل"]
        assert names_for(library, "الساحل") == ["بحر.الساحل"]
        assert names_for(library, "بحر الساحل") == ["بحر.الساحل"]
        assert names_for(library, "3") == ["قطة 3"]
    finally:
        library.close()


def test_the_date_is_searchable_as_it_is_shown(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    try:
        stored = library.conn.execute("SELECT date FROM items LIMIT 1").fetchone()["date"]
        shown = stored[:16]  # ما يُعرض على البطاقة: إلى الدقيقة
        assert names_for(library, shown) == sorted(NAMES), shown
    finally:
        library.close()
