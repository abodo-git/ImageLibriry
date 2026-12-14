"""حذف ثم استرجاع يعيد المكتبة إلى ما كانت عليه بالضبط، لا «يعيد الملف».

المعكوس يُقاس بالفرق بين الحالتين: الصفّ بكل أعمدته، وكل ملف على القرص
ببصمته، وسجلّا الفشل، وعضوية التكرار، وفهرس البحث. وأي فرق يُطبع، لأنه هو
التعداد الناقص.

والحالة التي تنكسر وحدها هي التي يتغيّر فيها المسار عند العودة: ملف جديد أخذ
اسم الصورة وهي في السلة، فتعود باسم آخر. حينها يجب أن تتبعها كل السجلات
المفتاحها المسار، وإلا حُرم الملف الجديد من مصغرته.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from PIL import Image

from core import Library

IGNORED_COLUMNS = {"updated_at"}  # يتغيّر مع كل كتابة، وليس من الحالة


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=False)
    folder = lib.data_dir / "a"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / "p.jpg", quality=92)
    Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / "twin.jpg", quality=92)
    lib.scan()
    yield lib
    lib.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _key(path: Path, root: Path) -> str:
    """مفتاح الملف داخل المكتبة، موحَّداً للفاصل وحالة الأحرف: للمقارنة لا للفتح.

    ``as_posix`` ممنوع في الاختبارات هنا: يقارن بكتابة لينكس وحدها فيفشل على
    ويندوز ولو كان الملف نفسه (يحرسه tests/test_windows_paths.py).
    """
    relative = str(path.relative_to(root))
    return os.path.normcase(relative.replace("\\", "/"))


def snapshot(lib: Library) -> dict:
    """كل ما يجب أن يعود: الصفوف، والملفات، والسجلات، والفهرس."""
    columns = [row[1] for row in lib.conn.execute("PRAGMA table_info(items)")]
    items = {}
    for row in lib.conn.execute("SELECT * FROM items"):
        items[row["rel_path"]] = {
            name: row[name] for name in columns if name not in IGNORED_COLUMNS
        }
    files = {}
    for path in sorted(lib.root.rglob("*")):
        if not path.is_file():
            continue
        relative = _key(path, lib.root)
        if relative.startswith("library.db"):
            continue
        files[relative] = _digest(path)
    tables = {}
    for table in (
        "thumb_failures",
        "colour_failures",
        "duplicate_members",
        "duplicate_groups",
    ):
        columns = "rel_path" if table in ("thumb_failures", "colour_failures",
                                          "duplicate_members") else "id"
        tables[table] = sorted(r[0] for r in lib.conn.execute(
            f"SELECT {columns} FROM {table}"
        ))
    found = sorted(entry.rel_path for entry in lib.search("p.jpg"))
    return {"items": items, "files": files, "tables": tables, "search": found}


def diff(before: dict, after: dict) -> str:
    """الفرق بين الحالتين، سطراً سطراً - هو التعداد الناقص."""
    lines: list[str] = []
    for section in ("items", "files", "tables", "search"):
        old, new = before[section], after[section]
        if old == new:
            continue
        if isinstance(old, dict):
            for key in sorted(set(old) | set(new)):
                if old.get(key) != new.get(key):
                    lines.append(f"{section}[{key}]: قبل={old.get(key)!r} بعد={new.get(key)!r}")
        else:
            if old != new:
                lines.append(f"{section}: قبل={old!r} بعد={new!r}")
    return "\n".join(lines) or "لا فرق"


def test_trash_then_restore_returns_the_library_exactly(library: Library) -> None:
    lib = library
    entry = next(e for e in lib.entries.values() if e.rel_path == "a/p.jpg")
    lib.ensure_thumbnail(entry)
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    lib.link_duplicates(["a/p.jpg", "a/twin.jpg"])
    lib.record_thumb_failure("a/p.jpg", "سبب مصغرة")
    lib.record_colour_failure("a/p.jpg", "سبب لون")
    before = snapshot(lib)

    lib.trash(entry)
    lib.restore_from_trash(entry)

    after = snapshot(lib)
    assert before == after, "الاسترجاع لم يُعد الحالة كما كانت:\n" + diff(before, after)


def test_restore_under_a_new_name_carries_the_path_keys(library: Library) -> None:
    """ملف جديد أخذ الاسم وهي في السلة: تعود باسم آخر، فلتتبعها سجلاتها."""
    lib = library
    entry = next(e for e in lib.entries.values() if e.rel_path == "a/p.jpg")
    lib.ensure_thumbnail(entry)
    lib.record_thumb_failure("a/p.jpg", "تعذّرت قراءة الصورة")
    lib.record_colour_failure("a/p.jpg", "سبب لون")
    lib.trash(entry)

    # اسم الصورة صار مشغولاً بملف جديد.
    Image.new("RGB", (800, 600), (200, 60, 40)).save(
        lib.data_dir / "a" / "p.jpg", quality=92
    )
    lib.scan()
    assert lib.row("a/p.jpg") is not None

    lib.restore_from_trash(entry)
    assert entry.rel_path != "a/p.jpg", "لم يتغيّر الاسم، فالاختبار لا يقيس الحالة"

    for table in ("thumb_failures", "colour_failures"):
        paths = [r[0] for r in lib.conn.execute(f"SELECT rel_path FROM {table}")]
        assert paths == [entry.rel_path], f"{table}: {paths}"
    # والعاقبة بعد الفحص التالي: الصورة الجديدة على المسار القديم تحصل على
    # مصغرتها، بدل أن يحرمها سجلّ عالق على مسارها.
    lib.scan()
    assert lib.row("a/p.jpg") is not None
    assert "a/p.jpg" in lib.next_missing_thumbs(50)
    lib.fill_missing_thumbs(10)
    assert lib.row("a/p.jpg")["thumb"] is not None
