"""اختبارات حذف المكرر: البصمة الجزئية تجمع، والبصمة الكاملة وحدها تحذف."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from core import Library, full_hash


@pytest.fixture(autouse=True)
def close_libraries(monkeypatch):
    opened: list[Library] = []
    original_init = Library.__init__

    def tracked(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Library, "__init__", tracked)
    yield
    for library in opened:
        library.close()


def noisy_image(path: Path) -> Path:
    """JPEG كبير بما يكفي ليتجاوز أول 128 كيلوبايت."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.effect_noise((900, 700), 64).convert("RGB")
    image.save(path, "JPEG", quality=95)
    assert path.stat().st_size > 200_000
    return path


def test_identical_files_are_verified_and_moved_to_trash(tmp_path: Path) -> None:
    first = noisy_image(tmp_path / "Data" / "d" / "2026-06-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-06-02_101010.jpg"
    second.write_bytes(first.read_bytes())

    library = Library(root=tmp_path)
    keep = "d/2026-06-01_101010.jpg"
    other = "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep, other])

    assert full_hash(first) == full_hash(second)
    moved = library.dedupe_group([keep, other], keep)

    assert moved == 1
    assert library.count("trashed") == 1
    assert first.exists()
    assert not second.exists()
    assert library.duplicate_group_of(keep) is None


def test_a_partial_hash_match_never_deletes(tmp_path: Path) -> None:
    """حجم متساوٍ وأول 128 كيلوبايت متطابق، والذيل مختلف: لا حذف."""
    first = noisy_image(tmp_path / "Data" / "d" / "2026-06-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-06-02_101010.jpg"
    # نفس البداية ونفس الحجم، وذيل مختلف: البصمة الجزئية متطابقة والكاملة لا
    base = first.read_bytes()
    first.write_bytes(base + b"XX")
    second.write_bytes(base + b"YY")

    library = Library(root=tmp_path)
    keep = "d/2026-06-01_101010.jpg"
    other = "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep, other])

    rows = {row["rel_path"]: row for row in library.conn.execute("SELECT * FROM items")}
    assert rows[keep]["size"] == rows[other]["size"]
    assert rows[keep]["content_hash"] == rows[other]["content_hash"]
    assert full_hash(first) != full_hash(second)

    verdict = library.verify_duplicate_group([keep, other])
    assert verdict.ok is False
    assert verdict.problems

    with pytest.raises(ValueError):
        library.dedupe_group([keep, other], keep)

    assert library.count("trashed") == 0
    assert first.exists() and second.exists()


@pytest.mark.skipif(
    os.name == "nt", reason="chmod لا يمنع القراءة على ويندوز، فالاختبار بلا معنى هناك"
)
def test_an_unreadable_member_blocks_the_whole_group(tmp_path: Path) -> None:
    first = noisy_image(tmp_path / "Data" / "d" / "2026-06-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-06-02_101010.jpg"
    second.write_bytes(first.read_bytes())

    library = Library(root=tmp_path)
    keep = "d/2026-06-01_101010.jpg"
    other = "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep, other])
    second.chmod(0o000)
    try:
        verdict = library.verify_duplicate_group([keep, other])
        assert verdict.ok is False
        assert verdict.unreadable == [other]
    finally:
        second.chmod(0o600)


def test_a_member_that_cannot_be_hashed_blocks_the_whole_group(
    tmp_path: Path, monkeypatch
) -> None:
    """نفس القاعدة، بطريقة تعمل على كل منصة: عضو تعذّرت قراءته يوقف المجموعة."""
    import core as core_module

    first = noisy_image(tmp_path / "Data" / "d" / "2026-06-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-06-02_101010.jpg"
    second.write_bytes(first.read_bytes())

    library = Library(root=tmp_path)
    keep = "d/2026-06-01_101010.jpg"
    other = "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep, other])

    real_hash = core_module.full_hash

    def failing_hash(path: Path) -> str | None:
        if Path(path).name == "2026-06-02_101010.jpg":
            return None
        return real_hash(path)

    monkeypatch.setattr(core_module, "full_hash", failing_hash)

    verdict = library.verify_duplicate_group([keep, other])
    assert verdict.ok is False
    assert verdict.unreadable == [other]

    with pytest.raises(ValueError):
        library.dedupe_group([keep, other], keep)
    assert library.count("trashed") == 0
    assert first.exists() and second.exists()


def test_duplicate_groups_live_skips_trashed_members(tmp_path: Path) -> None:
    first = noisy_image(tmp_path / "Data" / "d" / "2026-06-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-06-02_101010.jpg"
    second.write_bytes(first.read_bytes())

    library = Library(root=tmp_path)
    keep = "d/2026-06-01_101010.jpg"
    other = "d/2026-06-02_101010.jpg"
    library.link_duplicates([keep, other])
    assert len(library.duplicate_groups_live()) == 1

    library.trash(library.entries.get(other))
    assert library.duplicate_groups_live() == []
