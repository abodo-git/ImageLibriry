"""قاعدة: بعد الإيقاف، كل صورة إمّا كاملة أو لم تُمسّ — ويُقاس ذلك على القرص.

ثلاث عمليات تُوقف بين صورة وأخرى: التدوير، والتصدير، والنقل إلى السلة. السؤال
ليس عدد الملفات بل الحالة: هل تُصلح نفسها، أم تحتاج يد صاحبها؟ ولكل واحدة جواب
مكتوب هنا.
"""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path

from PIL import Image, ImageDraw

from core import EXPORT_PARTIAL_PREFIX, Library


def library_with_three(tmp_path: Path) -> Library:
    """صور غير متناظرة: صورة لون واحد لا يتغيّر ملفها بالتدوير."""
    root = tmp_path / "lib"
    for index in (1, 2, 3):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = Image.new("RGB", (120, 90), (index * 60, 20, 30))
        ImageDraw.Draw(picture).rectangle([0, 0, 40, 30], fill=(250, 250, 250))
        picture.save(path)
    library = Library(root=root, scan_now=True)
    while library.fill_missing_thumbs(50):
        pass
    return library


def stop_after(limit: int):
    seen: list[int] = []

    def progress(done: int, total: int, name: str) -> None:
        seen.append(done)

    def should_stop() -> bool:
        return len(seen) >= limit

    return progress, should_stop


def test_rotation_stops_between_photos_and_leaves_no_half_state(tmp_path: Path) -> None:
    """التدوير يُحفظ في الفهرس: صورة دُوّرت كاملة، وأخرى لم تُمسّ."""
    library = library_with_three(tmp_path)
    try:
        entries = list(library.all_entries())
        thumbs_before = {entry.rel_path: entry.thumb_path.read_bytes() for entry in entries}
        progress, should_stop = stop_after(1)

        report = library.rotate_entries(entries, progress=progress, should_stop=should_stop)

        assert report.cancelled is True
        assert report.rotated == 1, report
        rotated = [entry for entry in library.all_entries() if entry.rotate]
        assert len(rotated) == 1, rotated
        # المصغّرة أُعيد بناؤها للصورة المدوّرة، ولم تُمسّ مصغّرة غيرها.
        turned = rotated[0]
        assert turned.thumb_path.read_bytes() != thumbs_before[turned.rel_path]
        for entry in library.all_entries():
            if entry.rel_path == turned.rel_path:
                continue
            assert entry.rotate == 0
            assert entry.thumb_path.read_bytes() == thumbs_before[entry.rel_path]
        # والحالة تُصلح نفسها: لا مصغّرة قديمة الإعدادات بعد الإيقاف.
        assert library.integrity_report().stale_settings == []
    finally:
        library.close()


def test_export_stops_between_photos_and_writes_no_half_file(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        entries = list(library.all_entries())
        progress, should_stop = stop_after(1)

        report = library.export_entries(entries, progress=progress, should_stop=should_stop)

        assert report.cancelled is True
        assert report.written == 1, report
        folder = library.edited_dir
        written = sorted(path.name for path in folder.iterdir())
        assert len(written) == 1, written
        assert not any(name.endswith(".part") for name in written), written
    finally:
        library.close()


def test_a_leftover_partial_from_a_crashed_export_is_removed(tmp_path: Path) -> None:
    """ملف نصف مكتوب بعد انقطاع: اسمه يقول لمن هو، ويُزال عند التصدير التالي."""
    library = library_with_three(tmp_path)
    try:
        entry = library.all_entries()[0]
        folder = library.edited_dir
        folder.mkdir(parents=True, exist_ok=True)
        stale = folder / f"{EXPORT_PARTIAL_PREFIX}p1-edited.jpg.part"
        stale.write_bytes(b"half")
        old = time.time() - 600
        os.utime(stale, (old, old))
        live = folder / f"{EXPORT_PARTIAL_PREFIX}other-edited.jpg.part"
        live.write_bytes(b"being written now")

        library.export_entry(entry)

        assert not stale.exists(), "بقي ملف نصف مكتوب في مجلد المستخدم"
        assert live.exists(), "أُزيل ملف كُتب في اللحظة نفسها (تصدير جارٍ)"
    finally:
        library.close()


def test_batch_trash_stops_and_the_undo_restores_only_what_moved(tmp_path: Path) -> None:
    library = library_with_three(tmp_path)
    try:
        entries = list(library.all_entries())
        progress, should_stop = stop_after(1)

        report = library.trash_entries(entries, progress=progress, should_stop=should_stop)

        assert report.cancelled is True
        assert report.trashed == 1, report
        assert library.count("trashed") == 1
        assert library.count("ok") == 2
        # كل صورة إمّا في مكانها أو في السلة بملفها: لا ملف ذهب وصفّ بقي.
        assert library.integrity_report().missing == []
        moved = library.trashed_entries()[0]
        assert moved.path.exists()
        restored = library.restore_from_trash(moved)
        assert Path(restored.path).exists()
        assert library.count("ok") == 3
    finally:
        library.close()


def crash_between_move_and_row(library: Library, rel_path: str) -> Path:
    """يصنع الحالة التي يتركها انقطاع بين نقل الملف وتحديث صفّه.

    النيّة تُكتب كما يكتبها ``trash``، والملف يُنقل كما ينقله، والصفّ يبقى
    «ok» كما يبقى. هذا ما على القرص بعد الانقطاع، لا تعديل في الكود.
    """
    entry = library.entries[rel_path]
    target = library.trash_dir / "20260101-000000" / Path(library.data_rel_path(rel_path))
    target.parent.mkdir(parents=True, exist_ok=True)
    library.conn.execute(
        "INSERT INTO trash_intents(ts, name, from_rel, to_path) VALUES(?, ?, ?, ?)",
        ("2026-01-01T00:00:00", entry.name, rel_path, str(target)),
    )
    library.conn.commit()
    entry.path.rename(target)
    return target


def test_a_trash_interrupted_between_the_move_and_the_row_is_finished_at_startup(
    tmp_path: Path,
) -> None:
    """انقطاع في النقل إلى السلة: الملف في السلة والصفّ في المكتبة، فمن يراه؟"""
    library = library_with_three(tmp_path)
    target = crash_between_move_and_row(library, "a/p1.jpg")
    assert library.row("a/p1.jpg")["status"] == "ok", "الحالة قبل الإقلاع"
    library.conn.close()

    reopened = Library(root=tmp_path / "lib", scan_now=False)
    assert reopened.row("a/p1.jpg") is None, "الصفّ القديم على مسار فارغ"
    row = reopened.conn.execute(
        "SELECT * FROM items WHERE status = 'trashed'"
    ).fetchone()
    assert row is not None, "الصورة لم تُنقل في الفهرس"
    assert (tmp_path / "lib" / row["trash_path"]).exists()
    assert Path(row["trash_path"]) == target.relative_to(tmp_path / "lib")
    said = [n for n in reopened.notices if "لم يكتمل النقل إلى السلة" in n]
    assert said, reopened.notices
    assert "p1" in said[0]
    # النيّة استُهلكت، فلا يُقال ذلك عند كل إقلاع بعده.
    assert reopened.conn.execute("SELECT COUNT(*) FROM trash_intents").fetchone()[0] == 0


def test_an_intent_whose_file_never_moved_leaves_the_photo_alone(tmp_path: Path) -> None:
    """نيّة كُتبت ثم لم يُنقل الملف: الصورة في مكانها، ولا يُدّعى أنها في السلة."""
    library = library_with_three(tmp_path)
    entry = library.entries["a/p2.jpg"]
    library.conn.execute(
        "INSERT INTO trash_intents(ts, name, from_rel, to_path) VALUES(?, ?, ?, ?)",
        (
            "2026-01-01T00:00:00",
            entry.name,
            "a/p2.jpg",
            str(library.trash_dir / "x" / "a" / "p2.jpg"),
        ),
    )
    library.conn.commit()
    library.conn.close()

    reopened = Library(root=tmp_path / "lib", scan_now=False)
    assert reopened.row("a/p2.jpg")["status"] == "ok"
    assert not [n for n in reopened.notices if "لم يكتمل النقل إلى السلة" in n]
    assert reopened.conn.execute("SELECT COUNT(*) FROM trash_intents").fetchone()[0] == 0


def test_a_completed_trash_leaves_no_intent_behind(tmp_path: Path) -> None:
    """النقل الذي تمّ لا يترك نيّة، وإلا أُكمل عند الإقلاع نقلٌ وقع أصلاً."""
    library = library_with_three(tmp_path)
    library.trash(library.entries["a/p3.jpg"])
    assert library.conn.execute("SELECT COUNT(*) FROM trash_intents").fetchone()[0] == 0
    library.conn.close()
    reopened = Library(root=tmp_path / "lib", scan_now=False)
    assert not [n for n in reopened.notices if "لم يكتمل النقل إلى السلة" in n]


def test_an_intent_is_not_finished_while_the_file_is_still_in_data(tmp_path: Path) -> None:
    """ملف في مكانه وملف آخر في مسار السلة: الصفّ لا يُقال عنه «في السلة».

    الاسم نفسه في السلة من صورة سابقة ليس دليل نقل؛ الدليل أن المسار في Data
    خلا. بلا هذا الشرط تُعلَن صورة في المكتبة «في السلة» ويُفقد مسارها.
    """
    library = library_with_three(tmp_path)
    entry = library.entries["a/p2.jpg"]
    target = library.trash_dir / "20260101-000000" / Path(library.data_rel_path("a/p2.jpg"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes("صورة أخرى في السلة".encode())
    library.conn.execute(
        "INSERT INTO trash_intents(ts, name, from_rel, to_path) VALUES(?, ?, ?, ?)",
        ("2026-01-01T00:00:00", entry.name, "a/p2.jpg", str(target)),
    )
    library.conn.commit()
    library.conn.close()

    reopened = Library(root=tmp_path / "lib", scan_now=False)
    assert entry.path.exists(), "الملف ما زال في Data"
    assert reopened.row("a/p2.jpg")["status"] == "ok"
    assert not [n for n in reopened.notices if "لم يكتمل النقل إلى السلة" in n]


def test_a_rotation_cut_after_the_row_leaves_a_thumb_the_startup_job_rebuilds(
    tmp_path: Path, monkeypatch
) -> None:
    """الصفّ يُكتب بلا مصغرة قبل بنائها: انقطاع بعده يُصلحه عمل الإقلاع الخلفي."""
    library = library_with_three(tmp_path)
    entry = library.entries["a/p1.jpg"]

    def die(_entry):
        raise OSError("انقطاع بعد كتابة الصفّ")

    monkeypatch.setattr(library, "_rebuild_after_change", die)
    with contextlib.suppress(OSError):
        library.rotate_entry(entry, 1)
    monkeypatch.undo()

    row = library.row("a/p1.jpg")
    assert row["rotate"] == 1, "الدوران محفوظ"
    assert row["thumb"] is None, "الصفّ لا يدّعي مصغرة لم تُبنَ"
    assert "a/p1.jpg" in library.next_missing_thumbs(50), "الإقلاع يعرف أنه عليه بناءها"
