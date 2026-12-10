"""قاعدة: نسخة في السلة لا تُستبدل بنسخة أخرى في السلة.

اسم خانة السلة كان من المسار والثانية، وshutil.move على ملف قائم يكتب فوقه
بلا سؤال. فصورة تصل إلى الاسم نفسه في الثانية نفسها كانت تمحو النسخة التي
سبقتها في السلة، والنسخة الوحيدة الباقية من صورة لا تُستبدل أبداً.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

import core
from core import Library


class FrozenDatetime(datetime):
    """ساعة متجمّدة: الثانية لا تتغيّر بين عمليتين، وهو الشرط الوحيد للتصادم."""

    @classmethod
    def now(cls, tz=None):  # noqa: ANN001 - توقيع datetime.now
        return cls(2026, 12, 10, 13, 0, 0)


def test_a_second_trash_in_the_same_second_keeps_both_files(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(core, "datetime", FrozenDatetime)
    path = tmp_path / "Data" / "d" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    try:
        library.scan()
        entry = library.entries["d/2026-09-01_101010.jpg"]
        library.trash(entry)
        first = tmp_path / library.row(entry.rel_path)["trash_path"]
        assert first.exists()

        # الصورة تعود، ونسخة أخرى تحتل خانتها القديمة في السلة
        library.restore_from_trash(entry)
        marker = b"copy that must survive a later trash"
        first.parent.mkdir(parents=True, exist_ok=True)
        first.write_bytes(marker)

        library.trash(entry)

        second = tmp_path / library.row(entry.rel_path)["trash_path"]
        assert second != first, "السلة أعادت استخدام الاسم نفسه"
        assert first.exists() and first.read_bytes() == marker
        assert second.exists() and second.read_bytes() != marker
    finally:
        library.close()
