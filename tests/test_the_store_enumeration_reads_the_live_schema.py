"""تعداد المخازن يُقرأ من الفهرس الحاضر (pragma) لا من نصّ الإنشاء.

قيس (00:17): تسعة أعمدة في `items` تُضاف بـ`ALTER TABLE` بعد الإنشاء (`colour`،
`folder`، `date_source`، `time_known`، `thumb_stamp`، `card`، `fit`، `angle`،
`rotate`)، وعمودان في `duplicate_members` (`size`، `mtime`). فحارس يقرأ نصّ
`CREATE TABLE` يحرس نصف الجدول، ويبقى نصفه بلا حارس بلا صوت — وهو الصنف نفسه
الذي أُغلق في القرار 80: عدد محروس بلا تعريف لما يعدّه.

فالتعداد هنا من الفهرس الحاضر: كل جدول فيه عمود `rel_path` هو مخزن مفتاحه
المسار، ويُكتشف بالـpragma لا بقائمة مكتوبة. وجدول جديد بمفتاح مسار يدخل
التعداد بلا أن يُعدَّل هذا الملف، وفحص النقل يمشي عليه فيسقط إن لم يُنقل.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

from core import Library

# حكم كل مخزن مفتاحه المسار، مكتوباً. والتعداد من الفهرس الحاضر: جدول جديد
# بمفتاح مسار يدخل التعداد ويُسقط الفحص حتى يُكتب حكمه هنا.
CARRIED = {"thumb_failures", "colour_failures", "duplicate_members"}
MIRROR = {"items_fts"}  # يكتبه مشغّل على items، فمفتاحه rowid لا المسار
HISTORY = {"destructive_log"}  # يحفظ المسار القديم عمداً: تاريخ يُقرأ بعد أسبوع

# مخطط قديم: بلا الأعمدة التسعة التي تُضاف اليوم بـALTER TABLE.
OLD_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE items (
    rel_path     TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    date         TEXT NOT NULL,
    thumb        TEXT,
    crop         TEXT,
    content_hash TEXT,
    trash_path   TEXT,
    size         INTEGER NOT NULL DEFAULT 0,
    mtime        REAL NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ok',
    added_at     TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
"""


def path_keyed_tables(library: Library) -> set[str]:
    """كل جدول فيه عمود `rel_path` غير جدول الصور نفسه، من الفهرس الحاضر."""
    tables = {
        row["name"]
        for row in library.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    found: set[str] = set()
    for table in tables:
        columns = {
            row["name"] for row in library.conn.execute(f"PRAGMA table_info({table})")
        }
        if "rel_path" in columns and table != "items":
            found.add(table)
    return found


def photos(tmp_path: Path, count: int = 2) -> None:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for index in range(count):
        Image.new("RGB", (80, 60), (20 * index + 10, 40, 90)).save(
            folder / f"p{index}.jpg"
        )


def test_the_enumeration_finds_the_path_keyed_tables(tmp_path: Path) -> None:
    photos(tmp_path)
    library = Library(root=tmp_path)
    try:
        assert path_keyed_tables(library) == CARRIED | MIRROR | HISTORY
    finally:
        library.close()


def test_a_column_added_after_creation_is_seen(tmp_path: Path) -> None:
    """المخطط القديم لا يذكر الأعمدة التسعة: الفهرس الحاضر يذكرها."""
    (tmp_path / "Data" / "a").mkdir(parents=True)
    Image.new("RGB", (80, 60), (30, 60, 90)).save(tmp_path / "Data" / "a" / "p.jpg")
    with sqlite3.connect(tmp_path / "library.db") as conn:
        conn.executescript(OLD_SCHEMA)
        conn.execute(
            "INSERT INTO items(rel_path, name, date, added_at, updated_at)"
            " VALUES('a/p.jpg', 'p', '2026-09-01 10:10:10',"
            " '2026-09-01 10:10:10', '2026-09-01 10:10:10')"
        )
    library = Library(root=tmp_path, scan_now=False)
    try:
        columns = {
            row["name"] for row in library.conn.execute("PRAGMA table_info(items)")
        }
        for added in ("colour", "folder", "date_source", "time_known", "thumb_stamp"):
            assert added in columns, f"عمود يُضاف بعد الإنشاء لم يُرَ: {added}"
        # والتعداد ما زال يجد المخازن نفسها على مخطط أقدم.
        assert path_keyed_tables(library) == CARRIED | MIRROR | HISTORY
    finally:
        library.close()


def test_every_path_keyed_table_follows_a_move(tmp_path: Path) -> None:
    photos(tmp_path)
    library = Library(root=tmp_path)
    try:
        moved = next(entry for entry in library.all_entries() if entry.rel_path == "a/p0.jpg")
        other = next(entry for entry in library.all_entries() if entry.rel_path == "a/p1.jpg")
        library.record_thumb_failure(moved.rel_path, "cannot identify image file")
        library.record_colour_failure(moved.rel_path, "cannot identify image file")
        library.link_duplicates([moved.rel_path, other.rel_path])
        old = moved.rel_path
        library.move_to_category(moved, "سفر")
        assert moved.rel_path != old

        left_behind = {}
        for table in sorted(CARRIED):
            rows = [
                row["rel_path"]
                for row in library.conn.execute(f"SELECT rel_path FROM {table}")
            ]
            if old in rows:
                left_behind[table] = rows
        assert not left_behind, f"مخازن بقيت على المسار القديم: {left_behind}"

        # والمِرآة تتبع الصفّ بلا كاتب ثانٍ: البحث يجدها بمسارها الجديد.
        assert [entry.rel_path for entry in library.search("p0")] == [moved.rel_path]

        # والتاريخ يحفظ المسار كما كان لحظة الحذف عمداً: يُقرأ بعد أسبوع ليقول
        # ما ذهب. والمسار المسجَّل هنا هو مسار السلة (الصورة مرّت بالسلة)،
        # وهذا مرفوع إلى Main كملاحظة لا يُصلَح في هذه الوحدة.
        library.trash(moved)
        library.purge(moved)
        logged = [
            (row["name"], row["rel_path"])
            for row in library.conn.execute(
                "SELECT name, rel_path FROM destructive_log"
            )
        ]
        assert len(logged) == 1, logged
        assert logged[0][0] == "p0", logged
    finally:
        library.close()
