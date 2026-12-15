"""حذف نهائي يُبقي سجلّ فشل على مسار لا صورة له ولا صفّ.

قيس (21:44): صورة سُجّل فشل مصغرتها، ثم وُضعت في السلة ثم حُذفت نهائياً. سجلّها
انتقل معها إلى مسار السلة (``_carry_failure_records``)، ثم بقي هناك بعد أن ذهب
الملف والصفّ: ``thumb_failure_map()`` يحمل مساراً لا صفّ له ولا ملف، وشريط
التحذير يعدّه صورة تعذّرت مصغرتها في مكتبة لم تبق فيها صورة واحدة — ويشير
تفصيله إلى ``Data/Trash/<طابع>/…`` وهو مسار لا وجود له.

والسجلّ وصف مكان لا وصف صورة سابقة (RULE 6): مكان حُذفت منه الصورة نهائياً لا
يعود، فالسجلّ الذي يبقى عليه لا يصف شيئاً، وينمو بلا حدّ مع كل حذف نهائي لصورة
تعذّرت مصغرتها.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_source(tmp_path: Path) -> Path:
    source = tmp_path / "صور"
    source.mkdir(parents=True)
    # لونان مختلفان: صورتان متطابقتان تُعدّ إحداهما تكراراً فلا تُستورد.
    Image.new("RGB", (60, 40), (10, 20, 30)).save(source / "a.jpg")
    Image.new("RGB", (60, 40), (200, 40, 90)).save(source / "b.jpg")
    return source


def test_a_purged_photo_leaves_no_failure_record(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root, scan_now=False)
    try:
        library.import_folder(make_source(tmp_path))
        by_path = {entry.rel_path: entry for entry in library.all_entries()}
        doomed = by_path["صور/a.jpg"]
        keeper = by_path["صور/b.jpg"]
        library.record_thumb_failure(doomed.rel_path, "تعذّرت قراءة الصورة")
        library.record_colour_failure(doomed.rel_path, "تعذّرت قراءة الصورة")
        library.record_thumb_failure(keeper.rel_path, "تعذّرت قراءة الصورة")
        assert len(library.thumb_failure_map()) == 2

        library.trash(doomed)
        library.purge(doomed)

        # سجلّ الصورة المحذوفة ذهب معها، وسجلّ الصورة الباقية ما زال قائماً.
        assert library.thumb_failure_map() == {keeper.rel_path: "تعذّرت قراءة الصورة"}
        assert library.colour_failure_map() == {}
        assert library.count_colour_failures() == 0
        # ولا صفّ باقٍ على مسار السلة الذي حمله السجلّ في الطريق.
        rows = library.conn.execute(
            "SELECT rel_path FROM thumb_failures"
        ).fetchall()
        assert [row["rel_path"] for row in rows] == [keeper.rel_path]
    finally:
        library.close()
