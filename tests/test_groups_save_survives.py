"""فشل حفظ فهرس التكرار لا يقول «تعذّر» عن عملية نجحت.

`_save_groups` تُنادى بعد أن وقع الفعل (نُقل الملف إلى السلة، أو حُذف الصفّ).
ورفعُ استثناء منها يقول للمستخدم إن الحذف تعذّر وهو وقع، فيعيده أو يظنّ
الصورة في مكانها. والجدول مشتقّ من الذاكرة، فيُعاد بناؤه في التغيير التالي.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def make_library(tmp_path: Path) -> Library:
    first = make_image(tmp_path / "Data" / "d" / "2026-01-01_030405.jpg")
    second = tmp_path / "Data" / "d" / "2026-01-02_030405.jpg"
    second.write_bytes(first.read_bytes())
    library = Library(root=tmp_path)
    library.link_duplicates(["d/2026-01-01_030405.jpg", "d/2026-01-02_030405.jpg"])
    return library


def test_a_failing_group_save_does_not_report_the_move_as_failed(
    tmp_path: Path,
) -> None:
    """نقل المجموعة إلى السلة يقع فعلاً، ففشل حفظ فهرسها ليس فشل النقل."""
    library = make_library(tmp_path)
    keep, other = "d/2026-01-01_030405.jpg", "d/2026-01-02_030405.jpg"
    # جدول التكرار يسقط، فتفشل الكتابة فيه فعلاً (لا بحقن دالة).
    library.conn.execute("DROP TABLE duplicate_members")
    library.conn.commit()

    moved = library.dedupe_group([keep, other], keep)  # كان يرفع من داخلها

    assert moved == 1, moved
    # مفتاح الصفّ انتقل مع الملف إلى السلة، فالصورة تُوجد بمسارها الجديد.
    trashed = [e for e in library.trashed_entries() if e.name == library.entries[keep].name
               or e.rel_path.endswith(other.split("/")[-1])]
    assert len(trashed) == 1, [e.rel_path for e in trashed]
    assert trashed[0].status == "trashed"
    assert library.entries[keep].status == "ok"
    said = [note for note in library.notices if "فهرس التكرار" in note]
    assert said, library.notices
    assert "صورك في مكانها" in said[0], said[0]
    library.close()


def test_the_notice_is_said_once_not_on_every_change(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    library.conn.execute("DROP TABLE duplicate_members")
    library.conn.commit()
    for _ in range(2):
        library.link_duplicates(["d/2026-01-01_030405.jpg", "d/2026-01-02_030405.jpg"])
    said = [note for note in library.notices if "فهرس التكرار" in note]
    assert len(said) == 1, said
    library.close()
