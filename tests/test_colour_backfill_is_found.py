"""قاعدة: البصمة التي يملؤها الملء الخلفي هي التي تجعل الجار يُوجد.

``fill_missing_colours`` كان يُقاس على عدده: 300 بصمة مملوءة. والعدد قيمة؛
العاقبة أن ``similar_by_colour`` يعمل بعدها ولم يكن يعمل قبلها — لأن صورة بلا
بصمة لا تظهر في نتائج ولا تُسقط السؤال. والوجه الآخر: صورة لها بصمة لا
تُعاد قراءتها ولا تُستبدل.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library, colour_signature_rgb

BASE = (30, 90, 160)
CLOSE = (38, 95, 152)
FAR = (160, 60, 40)


def library_with_three_colours(tmp_path: Path) -> Library:
    data = tmp_path / "lib" / "Data" / "d"
    data.mkdir(parents=True)
    for name, colour in (
        ("2026-09-01_101010.jpg", BASE),
        ("2026-09-01_101011.jpg", CLOSE),
        ("2026-09-02_101010.jpg", FAR),
    ):
        Image.new("RGB", (320, 240), colour).save(data / name, quality=95)
    library = Library(root=tmp_path / "lib", scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def rel_of(library: Library, name: str) -> str:
    for entry in library.all_entries():
        if Path(entry.rel_path).name == name:
            return entry.rel_path
    raise AssertionError(f"{name} ليست في المكتبة")


def clear_signatures(library: Library) -> None:
    library.conn.execute("UPDATE items SET colour = NULL")
    library.conn.commit()


def test_a_filled_signature_makes_the_neighbour_findable(tmp_path: Path) -> None:
    library = library_with_three_colours(tmp_path)
    try:
        base = rel_of(library, "2026-09-01_101010.jpg")
        close = rel_of(library, "2026-09-01_101011.jpg")
        far = rel_of(library, "2026-09-02_101010.jpg")
        clear_signatures(library)
        assert library.similar_by_colour(base) == [], (
            "التمهيد فاشل: الجار يُوجد بلا بصمة، فلا يقيس الاختبار ما ادّعاه"
        )

        library.fill_missing_colours()

        found = [rel_path for rel_path, _distance in library.similar_by_colour(base)]
        assert close in found, "لم يُوجد الجار القريب بعد ملء البصمات"
        assert far not in found, "ظهر البعيد في «أقرب الصور لوناً»"
    finally:
        library.close()


def test_a_photo_that_has_a_signature_is_never_read(tmp_path: Path) -> None:
    """الملء يخصّ ``colour IS NULL`` وحده: صورة لها بصمة لا تُفتح أصلًا.

    وهذا ما يجعل المرور الثاني بلا قرص. القياس على الصور التي سُئل عن مصدرها،
    لا على البصمة وحدها — بصمة سليمة قد تبقى سليمة والملف مقروء في كل مرة.
    """
    library = library_with_three_colours(tmp_path)
    try:
        kept_path = rel_of(library, "2026-09-02_101010.jpg")
        kept = colour_signature_rgb((1, 2, 3))
        clear_signatures(library)
        library.conn.execute(
            "UPDATE items SET colour = ? WHERE rel_path = ?", (kept, kept_path)
        )
        library.conn.commit()
        empty_paths = sorted(
            entry.rel_path for entry in library.all_entries()
            if entry.rel_path != kept_path
        )

        read: list[str] = []
        real = library.colour_source_path

        def record(rel_path: str) -> Path:
            read.append(rel_path)
            return real(rel_path)

        library.colour_source_path = record  # type: ignore[method-assign]
        library.fill_missing_colours()

        assert kept_path not in read, "قُرئت صورة لها بصمة"
        assert sorted(read) == empty_paths, sorted(read)
        assert library.colour_of(kept_path) == kept, "استُبدلت بصمة كانت موجودة"
    finally:
        library.close()
