"""الحذف النهائي يترك أثراً في الفهرس، لا شريطاً يضيع مع النافذة.

إن أُغلق التطبيق في منتصف حذف نهائي، لا يعرف المستخدم ما ذهب وما بقي. فكل
حذف يُكتب صفاً غير مقروء، ويُعلَّم مقروءاً عند اكتمال العملية. ما بقي غير
مقروء يُقال له عند الإقلاع التالي بالاسم والعدد.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library, photo_count


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (30, 20), color).save(path)
    return path


def library_with_trash(tmp_path: Path, count: int = 3) -> Library:
    root = tmp_path / "lib"
    for index in range(count):
        make_image(
            root / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg",
            color=(index * 30, 20, 30),
        )
    library = Library(root=root)
    for entry in library.all_entries():
        library.trash(entry)
    return library


def test_a_permanent_delete_is_logged_then_acknowledged(tmp_path: Path) -> None:
    library = library_with_trash(tmp_path, 1)
    entry = library.trashed_entries()[0]
    library.purge(entry)

    # الصفّ الجديد يقول مسار المكتبة (لا مكان الملف في السلة) ويحمل مكان
    # الملف في عموده، والقرار 83.
    logged = library.unseen_destructive()
    assert [name for name, *_ in logged] == [entry.name]
    assert logged[0][1] == "d/2026-05-01_101010.jpg", logged[0][1]
    assert logged[0][2] and logged[0][2].startswith("Trash/"), logged[0][2]
    assert logged[0][3] == "library", logged[0][3]
    library.mark_destructive_seen()
    assert library.unseen_destructive() == []
    library.close()


def test_an_interrupted_purge_is_reported_on_the_next_launch(tmp_path: Path) -> None:
    library = library_with_trash(tmp_path, 3)
    entries = library.trashed_entries()
    # حذف نهائي مباشر بلا إعلان: هذا ما يتركه إغلاق التطبيق في منتصف الإفراغ
    library.purge(entries[0])
    library.purge(entries[1])
    library.close()

    again = Library(root=tmp_path / "lib", scan_now=False)
    said = [notice for notice in again.notices if "لم يكتمل الحذف النهائي" in notice]
    assert len(said) == 1
    assert photo_count(2) in said[0]
    assert entries[0].name in said[0]
    # قيلت مرة واحدة، فلا تتكرر في الإقلاع الذي بعده
    assert again.unseen_destructive() == []
    again.close()
    third = Library(root=tmp_path / "lib", scan_now=False)
    assert not [n for n in third.notices if "لم يكتمل الحذف النهائي" in n]
    third.close()


def test_a_completed_empty_leaves_nothing_to_report(tmp_path: Path) -> None:
    library = library_with_trash(tmp_path, 2)
    report = library.empty_trash()
    assert report.deleted == 2
    library.close()

    again = Library(root=tmp_path / "lib", scan_now=False)
    assert not [n for n in again.notices if "لم يكتمل الحذف النهائي" in n]
    again.close()
