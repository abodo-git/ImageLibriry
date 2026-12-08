"""قاعدة: إعادة تسمية تصنيف نقل حقيقي، وحذفه لا يمحو صورة.

التصنيف في هذا البرنامج مجلد على القرص، فالاسم ليس تسمية عرض: تغييره ينقل
ملفات، وحذفه يمسّ صوراً. ما يُقاس هنا: أن الصور تتبع الاسم الجديد ومعها صفوف
الفهرس، وأن الحذف يمرّ بالسلة حيث التراجع قائم، وأن ملفاً ليس صورة لا يُمسّ.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


def by_path(library: Library) -> dict:
    return {entry.rel_path: entry for entry in library.all_entries()}


def library_with_tree(tmp_path: Path) -> Library:
    for rel in ("طبيعة/جبال/2026-09-01_101010.jpg", "طبيعة/2026-09-02_101010.jpg"):
        path = tmp_path / "Data" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 90), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    while library.fill_missing_thumbs(50):
        pass
    return library


def test_renaming_a_category_moves_the_files_and_every_row(tmp_path: Path) -> None:
    library = library_with_tree(tmp_path)
    try:
        moved = library.rename_category("طبيعة", "مشاهد")
        assert moved == 2
        assert not (tmp_path / "Data" / "طبيعة").exists()
        entries = by_path(library)
        for rel in ("مشاهد/جبال/2026-09-01_101010.jpg", "مشاهد/2026-09-02_101010.jpg"):
            assert (tmp_path / "Data" / rel).exists(), rel
            entry = entries.get(rel)
            assert entry is not None, f"صف الفهرس لم يتبع الملف: {rel}"
            assert entry.thumb_path is not None and entry.thumb_path.exists(), rel
        assert library.categories() == ["مشاهد", "مشاهد/جبال"]
        assert "طبيعة/2026-09-02_101010.jpg" not in entries
        # البصمة تبقى مع الصورة: المسار تغيّر ولم يتغيّر المحتوى
        assert library.colour_of("مشاهد/2026-09-02_101010.jpg") is not None
    finally:
        library.close()


def test_rename_refuses_a_name_that_is_already_there(tmp_path: Path) -> None:
    library = library_with_tree(tmp_path)
    try:
        library.create_category("مشاهد")
        with pytest.raises(ValueError):
            library.rename_category("طبيعة", "مشاهد")
        assert (tmp_path / "Data" / "طبيعة" / "جبال").is_dir(), "نُقل المجلد رغم الرفض"
        assert "طبيعة/2026-09-02_101010.jpg" in by_path(library)
    finally:
        library.close()


def test_deleting_a_category_sends_its_photos_to_the_trash(tmp_path: Path) -> None:
    library = library_with_tree(tmp_path)
    try:
        report = library.delete_category("طبيعة")
        assert report.trashed == 2 and report.failed == 0
        assert not (tmp_path / "Data" / "طبيعة").exists()
        assert library.categories() == []
        assert library.count("ok") == 0
    finally:
        library.close()


def test_delete_keeps_a_file_that_is_not_a_photo(tmp_path: Path) -> None:
    """الحذف يتعامل مع مكتبة الصور، لا مع قرص المستخدم."""
    library = library_with_tree(tmp_path)
    try:
        note = tmp_path / "Data" / "طبيعة" / "ملاحظات.txt"
        note.write_text("not a photo", encoding="utf-8")
        report = library.delete_category("طبيعة")
        assert report.trashed == 2
        assert note.exists(), "حُذف ملف ليس صورة"
        assert (tmp_path / "Data" / "طبيعة").is_dir()
    finally:
        library.close()


def test_the_tree_is_built_from_the_paths_themselves(tmp_path: Path) -> None:
    """الشجرة من المسارات: الأب عقدة، والفرع ليس يتيماً، والترتيب أبجدي.

    الشريط الجانبي كان يعرض «طبيعة/جبال» بطاقة مستقلة عن «طبيعة» بلا أب.
    """
    library = library_with_tree(tmp_path)
    try:
        library.create_category("طبيعة/بحار")
        library.create_category("أشخاص")
        tree = library.category_tree()
        assert [node.path for node in tree] == ["أشخاص", "طبيعة"]
        nature = tree[1]
        assert [node.path for node in nature.children] == [
            "طبيعة/بحار",
            "طبيعة/جبال",
        ]
        assert all(node.children == [] for node in nature.children)
    finally:
        library.close()
