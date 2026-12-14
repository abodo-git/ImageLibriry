"""مواضع الدفعات الثلاثة التي كانت تكتب الحلقة بنفسها: تُثبت أنها تستعمل العقد.

العقد نفسه مُختبَر مرة واحدة في ``test_run_batch``. وهنا يُسأل كل موضع سؤالاً
واحداً: هل فشل عنصر بنوع لم يتوقّعه كاتبه يوقف الباقي؟ الحالات المبحوثة كانت
تلتقط أنواعاً بأسمائها - استيراد يلتقط ثلاثة أنواع، ونقل مجموعات يلتقط
``ValueError`` وحدها - فخطأ فهرس واحد في المنتصف يقطع الدفعة ويسكت.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import GroupVerdict, Library
from hashing import DedupeScanner


def make_image(path: Path, color=(20, 40, 60), size=(60, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def make_library(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    root.mkdir()
    return Library(root=root)


def test_one_unexpected_failure_does_not_stop_the_import(
    tmp_path: Path, monkeypatch
) -> None:
    """خطأ ليس من الأنواع الثلاثة (هنا RuntimeError) لا يقطع الاستيراد."""
    source = tmp_path / "src" / "رحلة"
    make_image(source / "أ.jpg")
    make_image(source / "ب.jpg", (90, 20, 20))
    make_image(source / "ج.jpg", (20, 90, 20))
    library = make_library(tmp_path)

    import shutil

    copies = {"count": 0}
    original = shutil.copy2

    def copy_that_breaks_once(src, dst, *args, **kwargs):
        copies["count"] += 1
        if Path(src).name == "ب.jpg":
            raise RuntimeError("عطل من مكتبة الصور")
        return original(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy_that_breaks_once)
    report = library.import_folder(source)
    monkeypatch.undo()

    # دليل أن الحقن وقع فعلاً: لولا هذا لكان الاختبار يمرّ على حقن ميت.
    assert copies["count"] >= 3, copies["count"]
    assert report.added == 2, report
    assert report.failed == 1
    assert report.failure_name == "ب.jpg"
    assert report.failure, "الفشل بلا سبب لا يقول للمستخدم شيئاً"
    assert sorted(entry.name for entry in library.all_entries()) == ["أ", "ج"]
    library.close()


def test_a_locked_index_on_one_group_does_not_stop_the_next_move(
    tmp_path: Path, monkeypatch
) -> None:
    """``dedupe_group`` الذي يرفع خطأ فهرس لم يكن يوقفه شيء في المنتصف."""
    root = tmp_path / "lib"
    (root / "Data" / "d").mkdir(parents=True)
    first = make_image(root / "Data" / "d" / "2026-05-01_101010.jpg")
    second = root / "Data" / "d" / "2026-05-02_101010.jpg"
    second.write_bytes(first.read_bytes())
    third = make_image(root / "Data" / "d" / "2026-06-01_101010.jpg", (10, 120, 200))
    fourth = root / "Data" / "d" / "2026-06-02_101010.jpg"
    fourth.write_bytes(third.read_bytes())
    library = Library(root=root)
    keep_a, other_a = "d/2026-05-01_101010.jpg", "d/2026-05-02_101010.jpg"
    keep_b, other_b = "d/2026-06-01_101010.jpg", "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep_a, other_a])
    library.link_duplicates([keep_b, other_b])

    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    real = library.dedupe_group
    calls: list[list[str]] = []

    def dedupe_that_locks_on_the_first(group: list[str], keep: str) -> int:
        calls.append(list(group))
        if keep == keep_a:
            raise sqlite3.OperationalError("database is locked")
        return real(group, keep)

    monkeypatch.setattr(library, "dedupe_group", dedupe_that_locks_on_the_first)
    try:
        results = {
            (keep_a, other_a): library.verify_duplicate_group([keep_a, other_a]),
            (keep_b, other_b): library.verify_duplicate_group([keep_b, other_b]),
        }
        instance._show_dedupe_review(results)
        review = page.dialogs[-1]
        review.actions[1].on_click(None)

        # الحقن وقع: نُودي على المجموعة الأولى فعلاً.
        assert calls and calls[0][0] == keep_a, calls
        # والمجموعة الثانية نُقلت رغم فشل الأولى.
        assert library.count("trashed") == 1
        rows = {
            row["rel_path"]: row["status"]
            for row in library.conn.execute("SELECT rel_path, status FROM items")
        }
        # مفتاح الصفّ انتقل مع الملف إلى السلة، فالبحث بالمسار الجديد.
        trashed_key = next(
            rel for rel, status in rows.items()
            if status == "trashed" and rel.endswith(other_b.split("/")[-1])
        )
        assert rows[trashed_key] == "trashed"
        assert rows[other_a] == "ok"
        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert any("مشغول" in text for text in texts), texts
    finally:
        instance.thumbs.stop()
        library.close()


def test_the_scan_of_groups_survives_a_group_that_raises(tmp_path: Path) -> None:
    """مسح المجموعات: مجموعة تُقرأ فيفشل قراءتها لا تُسقط بقية المسح."""
    library = make_library(tmp_path)
    groups = [["a/1.jpg", "a/2.jpg"], ["b/1.jpg", "b/2.jpg"], ["c/1.jpg", "c/2.jpg"]]
    seen: list[list[str]] = []

    def verify(group: list[str]) -> GroupVerdict:
        seen.append(list(group))
        if group[0].startswith("b/"):
            raise sqlite3.OperationalError("database is locked")
        return GroupVerdict(ok=True)

    library.verify_duplicate_group = verify  # type: ignore[method-assign]
    scanner = DedupeScanner(library)
    scanner.start(groups)
    scanner._thread.join(10)  # type: ignore[union-attr]

    assert len(seen) == 3, seen
    assert scanner.done == 3
    assert scanner.results[tuple(groups[0])].ok is True
    assert scanner.results[tuple(groups[2])].ok is True
    assert scanner.results[tuple(groups[1])].ok is False
    assert scanner.results[tuple(groups[1])].unreadable == groups[1]
    library.close()
