"""ترحيل library.json: صفّ غريب لا يُسقط بيانات المكتبة القديمة، والكلمة تقول الحاصل.

كانت الحلقة بلا حارس داخل معاملة واحدة. والتراجع الشامل يبدو نظيفاً، وهو أسوأ
من ترحيل نصفه: الفهرس يعود إلى حالة لا تُطابق الملف، وبيانات المستخدم القديمة
(الأسماء والتواريخ والقصّ) لا تُستورد، ولا كلمة تقول لماذا.

والنقل خارج المعاملة: كتابة الفهرس تنجح، والملف قد يبقى مقفولاً. الكلمة تقول
أيّهما حصل، لأن «نُقل» عن ملف ما زال في مكانه كذب يقرأه المستخدم بنفسه.
"""

from __future__ import annotations

import json
from pathlib import Path

import core
from core import Library


def legacy_with(tmp_path: Path, items: dict, duplicates: list | None = None) -> Path:
    path = tmp_path / "library.json"
    path.write_text(
        json.dumps({"items": items, "duplicates": duplicates or []}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def open_library(tmp_path: Path) -> Library:
    return Library(root=tmp_path)


def test_one_bad_row_does_not_drop_the_whole_legacy_library(
    tmp_path: Path, monkeypatch
) -> None:
    legacy_with(
        tmp_path,
        {
            "d/2026-01-01_101010.jpg": {"name": "الأولى", "date": "2026-01-01 10:10:10"},
            "d/2026-01-02_101010.jpg": {"name": "الثانية", "date": "2026-01-02 10:10:10"},
            "d/2026-01-03_101010.jpg": {"name": "الثالثة", "date": "2026-01-03 10:10:10"},
        },
    )
    real = core.folder_of
    hits = {"count": 0}

    def flaky(rel_path: str) -> str:
        if "2026-01-02" in rel_path:
            hits["count"] += 1
            raise ValueError("صفّ لا يُقرأ")
        return real(rel_path)

    # الترحيل يقع أثناء إنشاء المكتبة، فالحقن قبله لا بعده.
    monkeypatch.setattr(core, "folder_of", flaky)
    library = open_library(tmp_path)
    monkeypatch.undo()

    assert hits["count"] == 1, hits
    # الصفّان الآخران استُوردا: صفّ واحد لا يُسقط المكتبة القديمة.
    names = sorted(
        row["name"] for row in library.conn.execute("SELECT name FROM items")
    )
    assert names == sorted(["الأولى", "الثالثة"]), names
    said = [note for note in library.notices if "library.json" in note]
    assert said and "تعذّر" in said[-1], library.notices
    assert "2026-01-02_101010.jpg" in said[-1], said[-1]
    library.close()


def test_a_locked_legacy_file_is_not_reported_as_moved(
    tmp_path: Path, monkeypatch
) -> None:
    legacy = legacy_with(
        tmp_path, {"d/2026-01-01_101010.jpg": {"name": "الأولى", "date": "2026-01-01 10:10:10"}}
    )
    real = Path.replace

    def refuse(self, target):
        if self.name == "library.json":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, target)

    monkeypatch.setattr(Path, "replace", refuse)
    library = open_library(tmp_path)
    monkeypatch.undo()

    assert legacy.exists(), "الملف نُقل رغم أن النقل رُفض"
    said = [note for note in library.notices if "library.json" in note]
    assert said, library.notices
    assert "بقي ملف library.json في مكانه" in said[-1], said[-1]
    # والبيانات في الفهرس على أي حال: النقل ليس شرط الترحيل.
    assert library.conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()["n"] == 1
    library.close()
