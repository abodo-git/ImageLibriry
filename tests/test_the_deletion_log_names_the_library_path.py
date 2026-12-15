"""سجلّ الحذف النهائي يسمّي مسار المكتبة، ومكان الملف في عموده.

قيس (00:26): العمود `rel_path` كان يحمل `Trash/<طابع>/…` للصورة التي مرّت
بالسلة، ومسار المكتبة للصورة التي حُذفت نهائياً من مكانها. فيتغيّر معنى العمود
بالطريق الذي سلكته الصورة، ويقرأ صاحب المكتبة بعد أسبوع مساراً لم يكن في
مكتبته قط — والسجلّ نفسه يقول «حُذف نهائياً: …».

القرار (Main، 00:27): عمود واحد يعني شيئاً واحداً. المسار المخزَّن هو مسار
الصورة في المكتبة لحظة خروجها، على الطريقين؛ ومكان الملف في السلة حقيقة أخرى
في عمود مستقل (الاستعادة تحتاجه، وهو ليس المسار). والصفوف القديمة لا تُعاد
كتابتها — التخمين في سجلّ حذف أسوأ من الاعتراف بالجهل — فتُعلَّم في العرض.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def photos(tmp_path: Path, count: int = 1) -> Path:
    root = tmp_path / "lib"
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    for index in range(count):
        Image.new("RGB", (80, 60), (20 * index + 10, 40, 90)).save(
            folder / f"2026-05-0{index + 1}_101010.jpg"
        )
    return root


def test_a_photo_deleted_through_the_trash_is_logged_with_its_library_path(
    tmp_path: Path,
) -> None:
    library = Library(root=photos(tmp_path))
    try:
        entry = library.all_entries()[0]
        library_path = entry.rel_path
        library.trash(entry)
        library.purge(entry)

        logged = library.unseen_destructive()
        assert len(logged) == 1
        _name, rel_path, trash_path, path_kind = logged[0]
        assert rel_path == library_path, rel_path
        assert "Trash/" not in rel_path, rel_path
        assert trash_path and trash_path.startswith("Trash/"), trash_path
        assert path_kind == "library", path_kind
    finally:
        library.close()


def test_a_photo_deleted_from_the_library_directly_is_logged_the_same_way(
    tmp_path: Path,
) -> None:
    library = Library(root=photos(tmp_path))
    try:
        entry = library.all_entries()[0]
        library_path = entry.rel_path
        library.purge(entry)

        logged = library.unseen_destructive()
        assert len(logged) == 1
        _name, rel_path, trash_path, path_kind = logged[0]
        assert rel_path == library_path, rel_path
        assert trash_path is None, trash_path
        assert path_kind == "library", path_kind
    finally:
        library.close()


def test_a_row_written_before_the_change_is_labelled_not_trusted(tmp_path: Path) -> None:
    """صفّ قديم: مساره قد يكون مكان الملف في السلة، فيُقال ولا يُدّعى."""
    root = photos(tmp_path)
    library = Library(root=root)
    entry = library.all_entries()[0]
    library_path = entry.rel_path
    library.trash(entry)
    trash_path = library.row(entry.rel_path)["trash_path"]
    # صفّ كما كتبه الكود القديم: المسار هو مكان الملف، وبلا علامة.
    with library.conn:
        library.conn.execute(
            "INSERT INTO destructive_log(ts, name, rel_path, action, seen)"
            " VALUES('2026-12-15 23:00:00', ?, ?, 'purge', 0)",
            (entry.name, trash_path),
        )
    library.close()

    again = Library(root=root, scan_now=False)
    try:
        # الصفّ يُعلَن مقروءاً عند الإقلاع، فالفحص يقرأ ما قيل لا ما بقي.
        said = " ".join(
            notice for notice in again.notices if "لم يكتمل الحذف النهائي" in notice
        )
        assert "قبل تصحيح السجلّ" in said, said
        # والعلامة لا تُكتب له: صفّ قديم يبقى معترفاً بجهله.
        kinds = [
            row["path_kind"]
            for row in again.conn.execute("SELECT path_kind FROM destructive_log")
        ]
        assert kinds == [None], kinds
        assert library_path not in said, "ادّعى مساراً لم يُكتب في صفّه"
    finally:
        again.close()
