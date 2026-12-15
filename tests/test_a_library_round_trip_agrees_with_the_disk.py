"""رحلة كاملة على مكتبة واحدة: الأعداد في كل خطوة تُقارن بالقرص لا بنفسها.

قيس (20:23): كل الفحوص هنا تقيس خطوة واحدة (استيراد، نقل، سلة، إفراغ). وهذا
يقيس السلسلة: تُستورد أربع صور ومجلد فرعي، ثم تُنقل واحدة، ثم تُوضع في السلة،
ثم تُسترجع، ثم تُحذف أخرى نهائيًا — وفي كل خطوة يُعدّ **القرص** ويُقارن بعدد
الفهرس، فلا يمرّ اتفاق بين عدّادين يقيسان الخطأ نفسه.

وهذه حارسة تمرّ اليوم، لا عيبًا وجدته: قيس الرحلة كاملة فخرجت متطابقة.
والقيمة أنها تمسك انحدارًا في خطوة واحدة يظهر في الخطوة التالية: صورة تُحذف
مرتين، أو صفّ يبقى بعد إفراغ، أو استرجاع يعيد الصفّ بلا ملف.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library

PHOTOS = "*.jpg"


def on_disk(root: Path) -> list[Path]:
    """الصور في Data كما يراها القرص، لا كما يقول الفهرس.

    مسارات نسبية ككائنات ``Path`` لا كنصوص بفاصل واحد: المقارنة تجري بين
    كائنين، فيتساوى المسار على لينكس وعلى ويندوز (قاعدة فحوص المسارات).
    """
    return sorted(
        path.relative_to(root / "Data")
        for path in (root / "Data").rglob(PHOTOS)
        if path.is_file()
    )


def trashed_on_disk(root: Path) -> list[str]:
    # السلة جارة Data لا داخلها: ``Trash/<stamp>/<rel>`` من جذر المكتبة
    trash = root / "Trash"
    if not trash.exists():
        return []
    # الاسم داخل السلة يحفظ مسار الصورة الأصلي تحت طابع زمني: يُقارن الاسم وحده
    return sorted(path.name for path in trash.rglob(PHOTOS) if path.is_file())


def make_source(tmp_path: Path) -> Path:
    source = tmp_path / "صور"
    (source / "رحلة").mkdir(parents=True)
    for index in range(4):
        Image.new("RGB", (80, 60), (10 * index, 20, 30)).save(source / f"p{index}.jpg")
    Image.new("RGB", (80, 60), (1, 1, 1)).save(source / "رحلة" / "r.jpg")
    return source


def test_a_round_trip_agrees_with_the_disk_at_every_step(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    library = Library(root=root, scan_now=False)
    try:
        report = library.import_folder(make_source(tmp_path))
        assert report.added == 5, report.added
        assert len(on_disk(root)) == 5, on_disk(root)
        assert library.summary_counts()["ok"] == len(on_disk(root))

        moved = library.search("p1")[0]
        library.move_to_category(moved, "جديد")
        assert moved.rel_path == "جديد/p1.jpg", moved.rel_path
        assert Path(moved.rel_path) in on_disk(root), on_disk(root)
        assert library.summary_counts()["ok"] == len(on_disk(root))

        library.trash(moved)
        assert Path(moved.rel_path) not in on_disk(root), "الصورة بقيت في Data بعد السلة"
        assert trashed_on_disk(root) == ["p1.jpg"], trashed_on_disk(root)
        assert library.summary_counts()["ok"] == len(on_disk(root))
        assert len(library.trashed_entries()) == 1

        back = library.restore_from_trash(moved)
        assert Path(back.rel_path) in on_disk(root), on_disk(root)
        assert trashed_on_disk(root) == [], trashed_on_disk(root)
        assert library.summary_counts()["ok"] == len(on_disk(root))

        doomed = library.search("p2")[0]
        library.trash(doomed)
        library.purge(doomed)
        assert len(on_disk(root)) == 4, on_disk(root)
        assert trashed_on_disk(root) == [], "ملف بقي في السلة بعد الإفراغ"
        assert library.summary_counts()["ok"] == len(on_disk(root))
        assert library.summary_counts()["ok"] + len(library.trashed_entries()) == 4

        report = library.integrity_report()
        assert not (getattr(report, "missing", None) or []), report.missing
        assert not (getattr(report, "missing_in_trash", None) or []), report.missing_in_trash
        assert report.rows == len(on_disk(root)), (report.rows, on_disk(root))
    finally:
        library.close()
