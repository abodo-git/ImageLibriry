"""قاعدة: الصفحة وعددها يُقرآن من لقطة واحدة.

بين استعلام الصفحة واستعلام العدّ يكتب خيط الفحص أو الإفراغ على اتصاله، فكانت
الصفحة تعرض 119 صورة تحت عدّ يقول 120. في WAL معاملة قراءة تعطي لقطة ثابتة،
فالصفحة وعددها يقولا الشيء نفسه دائماً.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core import Library

COLUMNS = (
    "rel_path, folder, name, date, thumb, card, crop, rotate, angle,"
    " content_hash, trash_path, size, mtime, status, added_at, updated_at"
)
STAMP = "2026-01-01 00:00:00"


def add(conn: sqlite3.Connection, rel_path: str) -> None:
    conn.execute(
        f"INSERT INTO items({COLUMNS}) VALUES({','.join('?' * 16)})",
        (rel_path, "c", Path(rel_path).name, "2026-01-02 03:04:05", None, None,
         None, 0, 0.0, None, None, 0, 0.0, "ok", STAMP, STAMP),
    )


class WriterBetween:
    """اتصال يكتب من اتصال آخر قبل استعلامه الثاني، كما يفعل خيط خلفي."""

    def __init__(self, real: sqlite3.Connection, write) -> None:  # noqa: ANN001
        self._real = real
        self._write = write
        self._selects = 0

    def execute(self, sql, *args):  # noqa: ANN001, ANN201
        if sql.lstrip().upper().startswith("SELECT"):
            self._selects += 1
            if self._selects == 2:
                self._write()
        return self._real.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.fixture()
def library(tmp_path: Path):
    opened = Library(root=tmp_path, scan_now=False)
    add(opened.conn, "c/جبل-1.jpg")
    opened.conn.commit()
    yield opened
    opened.close()


def test_the_page_and_its_total_agree_when_a_writer_lands_between_them(
    library: Library,
) -> None:
    def write() -> None:
        other = sqlite3.connect(library.db_file)
        try:
            add(other, "c/جبل-2.jpg")
            other.commit()
        finally:
            other.close()

    real = library.conn
    library._local.conn = WriterBetween(real, write)
    try:
        page, total = library.page_with_total(0, 10)
    finally:
        library._local.conn = real

    assert len(page) == total, (
        f"الصفحة فيها {len(page)} والعدّ يقول {total}: قُرئا من حالتين"
    )
