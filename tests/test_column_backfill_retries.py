"""خطوة تعبئة عمود فشلت مرة واحدة: تُعاد، ولا يُعدّ وجود العمود دليلاً على أنها وقعت.

الاختبار يبدأ من قاعدة بيانات بالمخطّط القديم - بلا ``date_source`` وبلا
``folder`` - وفيها صفوف حقيقية. ثم يُفتح الفهرس ومعه مشغّل (trigger) في قاعدة
البيانات نفسها يُسقط كل تحديث على ``items``: فشل حقيقي من SQLite، لا دالة
محقونة. المطلوب ثلاثة: أن تُفتح المكتبة، وأن يُقال للمستخدم إن التعبئة لم تكتمل،
وألّا تُكتب علامة «تمّ» على عمل لم يقع. ثم يُزال المشغّل ويُفتح الفهرس من جديد:
تُكمَل التعبئة، وتُكتب العلامة.

وما كان قبل هذا: العمود يُضاف ويُعتمد عليه كعلامة، فإذا فشلت تعبئته بقي
``folder`` فارغاً أو ``date_source`` فارغاً إلى الأبد، ولا كلمة تقول ذلك.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

import core
from core import Library

OLD_DATE_SOURCE_BLOCK = (
    "    -- من أين جاء التاريخ: 'name' أو 'exif' أو 'mtime'."
    " NULL في صفّ قديم لا\n"
    "    -- نعرف مصدره، فلا يُقال عنه شيء بدل أن يُدَّعى.\n"
    "    date_source  TEXT,\n"
)
OLD_FOLDER_LINE = "    folder       TEXT NOT NULL DEFAULT '',\n"
FOLDER_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_items_folder ON items(folder);\n",
    "-- تغطية: GROUP BY folder مع شرط الحالة يُقرأ من الفهرس وحده\n"
    "CREATE INDEX IF NOT EXISTS idx_items_status_folder ON items(status, folder);\n",
)

BLOCK_UPDATES = """
CREATE TRIGGER test_block_updates BEFORE UPDATE ON items
BEGIN
    SELECT RAISE(ABORT, 'raised by the test');
END;
"""


def old_schema() -> str:
    """مخطّط ما قبل العمودين، مع فهارسهما: فهرس على عمود غائب يُسقط الإنشاء."""
    schema = core._SCHEMA
    assert OLD_DATE_SOURCE_BLOCK in schema
    assert OLD_FOLDER_LINE in schema
    schema = schema.replace(OLD_DATE_SOURCE_BLOCK, "").replace(OLD_FOLDER_LINE, "")
    for line in FOLDER_INDEXES:
        assert line in schema
        schema = schema.replace(line, "")
    return schema


def build_old_library(
    root: Path, *, midnight_row: bool = False, block_updates: bool = True
) -> None:
    """مكتبة بالمخطّط القديم، ومشغّل يُسقط التحديث إن أُريد فشل حقيقي."""
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    rows = [
        ("d/2026-05-01_101010.jpg", "صورة 2026-05-01", "2026-05-01 10:10:10"),
        ("d/IMG_0002.jpg", "IMG_0002", "2019-05-04 15:22:00"),
    ]
    if midnight_row:
        # صفّ وقتُه منتصف الليل ومعروف: ضبطه صاحبه، أو وقت لا يُعرف - والشكل
        # واحد، ولهذا لا يُعاد الحكم عليه.
        rows.append(("d/2020-01-01_000000.jpg", "منتصف الليل", "2020-01-01 00:00:00"))
    for rel_path, _, _ in rows:
        Image.new("RGB", (120, 80), (30, 90, 160)).save(root / "Data" / rel_path)
    conn = sqlite3.connect(root / "library.db")
    conn.executescript(old_schema())
    for rel_path, name, date in rows:
        conn.execute(
            "INSERT INTO items(rel_path, name, date, status, time_known,"
            " added_at, updated_at) VALUES(?, ?, ?, 'ok', 1, ?, ?)",
            (rel_path, name, date, date, date),
        )
    conn.commit()
    if block_updates:
        conn.executescript(BLOCK_UPDATES)
        conn.commit()
    conn.close()


def backfill_notices(library: Library) -> list[str]:
    return [said for said in library.notices if "تعذّر" in said]


def test_a_failed_backfill_says_so_and_is_retried_on_the_next_open(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lib"
    root.mkdir()
    build_old_library(root)

    library = Library(root=root, scan_now=False)
    try:
        rows = {
            row["rel_path"]: row
            for row in library.conn.execute(
                "SELECT rel_path, folder, date_source FROM items"
            )
        }
        assert set(rows) == {"d/2026-05-01_101010.jpg", "d/IMG_0002.jpg"}
        # التعبئة لم تقع، والصفوف باقية كما هي
        assert all(row["date_source"] is None for row in rows.values())
        assert all(row["folder"] == "" for row in rows.values())

        # ولم تُكتب علامة «تمّ» على عمل لم يقع
        flags = {
            row["key"]
            for row in library.conn.execute(
                "SELECT key FROM meta WHERE key IN (?, ?)",
                (core.DATE_SOURCE_META, core.FOLDER_META),
            )
        }
        assert flags == set(), f"عُلّمت خطوة بأنها تمّت وهي لم تتمّ: {flags}"

        # وقالت المكتبة إن التعبئة لم تكتمل، بالسبب وبما يراه المستخدم
        said = backfill_notices(library)
        # ثلاث خطوات تعبئة في هذا الفتح: مصدر التواريخ، والمجلدات، وبصمات
        # اللون - وكلها تمرّ على items فيصيبها المشغّل.
        assert len(said) == 3, said
        assert any("مصدر التواريخ" in line for line in said), said
        assert any("مجلدات الصور" in line for line in said), said
        assert any("بصمات اللون" in line for line in said), said
        assert all("التشغيل التالي" in line for line in said), said
        assert not any("blocked" in line or "raised by the test" in line for line in said), (
            f"عبر نصّ النظام إلى رسالة عربية: {said}"
        )

        # المكتبة تعمل رغم ذلك: العمود موجود، والصور في مكانها
        assert library.count("ok") == 2
        library.conn.execute("DROP TRIGGER test_block_updates")
        library.conn.commit()
    finally:
        library.close()

    again = Library(root=root, scan_now=False)
    try:
        rows = {
            row["rel_path"]: row
            for row in again.conn.execute(
                "SELECT rel_path, folder, date_source FROM items"
            )
        }
        assert rows["d/2026-05-01_101010.jpg"]["date_source"] == "name"
        assert rows["d/IMG_0002.jpg"]["date_source"] is None
        assert {row["folder"] for row in rows.values()} == {"d"}
        assert backfill_notices(again) == [], again.notices
        assert again._meta(core.COLOUR_SOURCE_META) == core.COLOUR_SOURCE_THUMB

        flags = {
            row["key"]
            for row in again.conn.execute(
                "SELECT key FROM meta WHERE key IN (?, ?)",
                (core.DATE_SOURCE_META, core.FOLDER_META),
            )
        }
        assert flags == {core.DATE_SOURCE_META, core.FOLDER_META}, flags
        assert again.count("ok") == 2
    finally:
        again.close()


def test_a_finished_backfill_is_not_run_again_and_touches_nothing(
    tmp_path: Path,
) -> None:
    """بعد نجاح التعبئة: لا تُعاد، ولا يُكتب صفّ من جديد، ولا إشعار."""
    root = tmp_path / "lib"
    root.mkdir()
    build_old_library(root)

    first = Library(root=root, scan_now=False)
    try:
        first.conn.execute("DROP TRIGGER test_block_updates")
        first.conn.commit()
    finally:
        first.close()

    second = Library(root=root, scan_now=False)
    try:
        assert backfill_notices(second) == [], second.notices
        # مصدر عُرف لا يُقلب إلى غيره: صفّ مسجّل 'exif' يبقى 'exif' ولو وافق
        # تاريخُ اسمه تاريخَه.
        second.conn.execute(
            "UPDATE items SET date_source = 'exif' WHERE rel_path = ?",
            ("d/2026-05-01_101010.jpg",),
        )
        second.conn.commit()
    finally:
        second.close()

    third = Library(root=root, scan_now=False)
    try:
        row = third.row("d/2026-05-01_101010.jpg")
        assert row is not None
        assert row["date_source"] == "exif"
        assert row["folder"] == "d"
        assert backfill_notices(third) == [], third.notices
    finally:
        third.close()


def test_the_time_known_step_runs_once_and_is_not_rejudged(tmp_path: Path) -> None:
    """العمود موجود وعلامته غائبة: تُكتب العلامة وحدها، ولا يُحكم على الصفوف.

    تمييز منتصف الليل عن وقت مجهول لا يفرّق بين صفّ جُهل وقته وصفّ اختار
    صاحبه منتصف الليل، فإعادة الحكم تفسد واحدة منهما. فمن كتب الوقت عنده
    منتصف الليل بيده يبقى معروفاً.
    """
    root = tmp_path / "lib"
    root.mkdir()
    build_old_library(root, midnight_row=True, block_updates=False)

    library = Library(root=root, scan_now=False)
    try:
        row = library.row("d/2020-01-01_000000.jpg")
        assert row is not None
        assert row["time_known"] == 1, "أُعيد الحكم على صفّ ضبط صاحبه منتصف الليل"
        assert library._meta(core.TIME_KNOWN_META) == "done"
        assert backfill_notices(library) == [], library.notices
    finally:
        library.close()
