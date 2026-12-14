"""قياس مؤقّت: كلفة سرد شجرة المصغرات (الطريقة القديمة) على هذا النظام.

هذا ملف قياس لا حارس: يطبع الرقمين ولا يحكم. يُحذف بعد قراءة الأرقام.
الطريقة القديمة منقولة حرفياً من d9b7fb8 حتى يكون الرقم قياساً لا إعادة كتابة.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import core
from core import Library

ROWS = 3000


def make_library(root: Path, rows: int = ROWS) -> Library:
    (root / "Data").mkdir(parents=True, exist_ok=True)
    library = Library(root=root)
    library.thumbs_dir.mkdir(parents=True, exist_ok=True)
    for index in range(rows):
        rel_path = f"d/IMG_{index:05d}.jpg"
        library._insert_entry(
            rel_path, f"صورة {index}", datetime(2026, 1, 1), date_source="name"
        )
        if index % 2 == 0:
            thumb = library.thumbs_dir / core.thumb_file_name(rel_path)
            thumb.write_bytes(b"x")
            library.conn.execute(
                "UPDATE items SET thumb = ? WHERE rel_path = ?",
                (library._thumb_rel(thumb), rel_path),
            )
    library.conn.commit()
    library.load()
    return library


def old_way(library: Library) -> list[str]:
    """paths_without_thumbnail كما كانت في d9b7fb8 (سرد الشجرة)."""
    failed = set(library.thumb_failure_map())
    existing = library._existing_thumbnails()
    paths: list[str] = []
    for row in library.conn.execute(
        "SELECT rel_path FROM items WHERE status = 'ok'"
        " ORDER BY date DESC, rel_path ASC"
    ):
        rel_path = row["rel_path"]
        if rel_path in failed:
            paths.append(rel_path)
            continue
        # بلا as_posix: حارس المسارات في test_windows_paths يمنعه في الاختبارات
        parent = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
        thumb_name = core.thumb_file_name(rel_path)
        name = f"{parent}/{thumb_name}" if parent else thumb_name
        if name not in existing:
            paths.append(rel_path)
    return paths


def test_measure_both_ways(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        start = time.perf_counter()
        old = old_way(library)
        old_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        new = library.paths_without_thumbnail()
        new_ms = (time.perf_counter() - start) * 1000
        platform = __import__("sys").platform
        # يفشل عمداً: pytest يبتلع المطبوعات في الاختبار الناجح، والفشل يُظهرها
        raise AssertionError(
            f"PROBE platform={platform} OLD {old_ms:.1f} ms ({len(old)} rows)"
            f" NEW {new_ms:.1f} ms ({len(new)} rows)"
            f" per-row old {old_ms / ROWS * 1000:.1f} us new {new_ms / ROWS * 1000:.1f} us"
        )
    finally:
        library.close()
