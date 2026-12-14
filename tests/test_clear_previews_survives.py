"""تنظيف المعاينات: معاينة واحدة مقفولة لا تُسقط التنظيف ولا تجعل الرسالة تكذب.

ملف المعاينة قد يكون مفتوحاً في نافذة العرض، وويندوز يقفل الملف المعروض.
الحلقة كانت بلا حارس: أول ملف مقفول يُسقط التنظيف كله، فلا يُحذف ما بعده
ولا تظهر رسالة تقول كم تحرّر.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_library(tmp_path: Path, count: int = 3) -> Library:
    for index in range(count):
        path = tmp_path / "Data" / "d" / f"2026-01-{index + 1:02d}_030405.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), (index * 60 % 255, 20, 30)).save(path)
    library = Library(root=tmp_path)
    library.scan()
    for entry in library.all_entries():
        library.preview_path(entry)
    return library


def test_a_locked_preview_does_not_stop_the_cleanup(tmp_path: Path, monkeypatch) -> None:
    library = make_library(tmp_path)
    previews = [p for p in library.preview_dir.glob("*") if p.is_file()]
    assert len(previews) == 3
    victim = previews[0]
    real = Path.unlink
    hits = {"count": 0}

    def refuse(self, *args, **kwargs):
        if self.name == victim.name:
            hits["count"] += 1
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse)
    report = library.clear_previews()

    assert hits["count"] == 1, hits
    assert report.failed == 1
    assert report.failure_name == victim.name
    assert report.failure, "فشل بلا سبب"
    # والبقية حُذفت: العدد والبايتات تقول ما حُذف فعلاً.
    assert report.deleted == 2, report
    assert report.freed > 0
    remaining = [p for p in library.preview_dir.glob("*") if p.is_file()]
    assert [p.name for p in remaining] == [victim.name]
    library.close()


def test_a_vanished_preview_does_not_break_the_stats(tmp_path: Path, monkeypatch) -> None:
    """معاينة اختفت بين السرد والقياس: يُقاس ما بقي، ولا يُسقط القياس كله."""
    library = make_library(tmp_path, count=2)
    previews = [p for p in library.preview_dir.glob("*") if p.is_file()]
    assert len(previews) == 2
    real = Path.stat
    hits = {"count": 0}

    def vanish(self, *args, **kwargs):
        if self.name == previews[0].name:
            hits["count"] += 1
            raise FileNotFoundError(2, "No such file or directory", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", vanish)
    count, size = library.preview_stats()

    assert hits["count"] >= 1, hits
    assert count == 1
    assert size > 0
    library.close()
