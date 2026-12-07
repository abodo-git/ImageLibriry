"""نقل النسخ المكررة: قراءة واحدة، وخيط، ورسالة تقول ما نُقل وما رُفض وما تُرك.

المراجعة تقرأ كل صورة بكاملها مرة. كان النقل يعيد القراءة نفسها على خيط
الرسم: نافذة متجمدة في الفعل الذي ينقل ملفات، وقراءة مضاعفة لما قُرئ قبل
قليل. الآن البصمة المحفوظة تُقبل للملف الذي لم تتغيّر حالته، والنقل في خيط
بزر إيقاف.
"""

from __future__ import annotations

import threading
from pathlib import Path

import flet as ft
import pytest
from test_ui_flows import FakePage, make_image

import core
import main as app_module
from core import GroupRefused, Library
from ui import base as base_module


def two_identical_photos(tmp_path: Path) -> tuple[Library, str, str]:
    first = make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    second = tmp_path / "Data" / "d" / "2026-05-02_101010.jpg"
    second.write_bytes(first.read_bytes())
    library = Library(root=tmp_path)
    keep, other = "d/2026-05-01_101010.jpg", "d/2026-05-02_101010.jpg"
    library.link_duplicates([keep, other])
    return library, keep, other


def test_a_verified_group_is_not_read_again_before_the_move(
    tmp_path: Path, monkeypatch
) -> None:
    library, keep, other = two_identical_photos(tmp_path)
    verdict = library.verify_duplicate_group([keep, other])
    assert verdict.ok is True
    assert len(verdict.digests) == 2

    calls: list[Path] = []
    real_hash = core.full_hash

    def counting(path: Path) -> str | None:
        calls.append(path)
        return real_hash(path)

    monkeypatch.setattr(core, "full_hash", counting)

    try:
        moved = library.dedupe_group([keep, other], keep, known=verdict)
        assert moved == 1
        # لم يتغيّر شيء منذ التحقق، فلا قراءة ثانية قبل النقل
        assert calls == []
    finally:
        library.close()


def test_a_file_changed_after_the_check_is_read_again_and_blocks_the_move(
    tmp_path: Path,
) -> None:
    library, keep, other = two_identical_photos(tmp_path)
    verdict = library.verify_duplicate_group([keep, other])
    changed = bytearray((tmp_path / "Data" / other).read_bytes())
    changed[-1] ^= 0xFF
    (tmp_path / "Data" / other).write_bytes(bytes(changed))

    try:
        with pytest.raises(GroupRefused) as raised:
            library.dedupe_group([keep, other], keep, known=verdict)
        assert raised.value.verdict.differing == [other]
        assert library.count("trashed") == 0
    finally:
        library.close()


def test_the_move_reports_what_it_moved(tmp_path: Path) -> None:
    library, keep, other = two_identical_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        results = {
            (keep, other): library.verify_duplicate_group([keep, other]),
        }
        instance._show_dedupe_review(results)
        review = page.dialogs[-1]
        review.actions[1].on_click(None)

        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert any("نُقلت إلى السلة" in text and "واحدة" in text for text in texts)
        assert library.count("trashed") == 1
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_stopped_move_says_what_it_left_alone(tmp_path: Path, monkeypatch) -> None:
    library, keep, other = two_identical_photos(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    def stopped_progress(title: str, total: int):
        bar = base_module.rtl_progress_bar(0)
        count = ft.Text("")
        name = ft.Text("")
        stop = threading.Event()
        stop.set()
        page.show_dialog(ft.AlertDialog(title=ft.Text(title)))
        return bar, count, name, stop

    monkeypatch.setattr(instance, "progress_dialog", stopped_progress)
    try:
        results = {
            (keep, other): library.verify_duplicate_group([keep, other]),
        }
        instance._show_dedupe_review(results)
        review = page.dialogs[-1]
        review.actions[1].on_click(None)

        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert any(
            "أُوقف النقل بعد" in text and "ولم يُنقل شيء" in text and "أعد التحقق" in text
            for text in texts
        )
        assert library.count("trashed") == 0
    finally:
        instance.thumbs.stop()
        library.close()
