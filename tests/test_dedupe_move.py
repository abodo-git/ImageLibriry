"""نقل النسخ المكررة: قراءة عند النقر، وخيط، ورسالة تقول ما نُقل وما رُفض وما تُرك.

المراجعة تقرأ كل صورة بكاملها، والنقل كان يقبل حكمها السابق للملف الذي لم
تتغيّر حالته توفيراً لقراءة ثانية. لكن الطابع والحجم يكذبان: ملف تغيّر
محتواه وبقي حجمه وطابعه (نسخٌ يحفظ الطابع، أو استرجاع من نسخة احتياطية) كان
يمرّ كأنه لم يتغيّر، فتُقال «متطابقتان» عن صورتين مختلفتين. الآن كل عضو يُقرأ
كاملاً عند النقر، والنقل في خيط بزر إيقاف.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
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


def test_the_click_reads_every_member_again_before_moving(
    tmp_path: Path, monkeypatch
) -> None:
    """الحذف يُبنى على قراءة الآن، لا على حكم المراجعة السابقة.

    القبول بالحكم السابق كان يُمرّر ملفاً تغيّر محتواه وبقي حجمه وطابعه (نسخٌ
    يحفظ الطابع، أو استرجاع من نسخة احتياطية): تُقال «متطابقتان» عن صورتين
    مختلفتين وتخرج إحداهما من المكتبة.
    """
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
        moved = library.dedupe_group([keep, other], keep)
        assert moved == 1
        # كل عضو يُقرأ كاملاً عند النقر
        assert sorted(path.name for path in calls) == sorted(
            [Path(keep).name, Path(other).name]
        )
    finally:
        library.close()


def test_a_changed_photo_with_the_same_size_and_timestamp_blocks_the_move(
    tmp_path: Path,
) -> None:
    """المصيدة: الحجم والطابع كما هما، والمحتوى غيره - فالنقل يُرفض.

    إعادة الطابع بدقة النانوثانية هي ما يجعل الطابع مطابقاً فعلاً؛ بدقة
    الفاصلة العائمة يتغيّر الطابع ويُقرأ الملف من جديد بلا مصيدة.
    """
    library, keep, other = two_identical_photos(tmp_path)
    target = tmp_path / "Data" / other
    stamp = os.stat(target)
    red = target.read_bytes()

    other_photo = tmp_path / "other.jpg"
    Image.new("RGB", (60, 40), (20, 200, 60)).save(other_photo, quality=90)
    green = other_photo.read_bytes()
    if len(green) < len(red):
        green = green + b"\x00" * (len(red) - len(green))
    else:
        red = red + b"\x00" * (len(green) - len(red))
    assert len(green) == len(red) and green != red
    target.write_bytes(green)
    os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    after = os.stat(target)
    assert after.st_size == stamp.st_size
    assert after.st_mtime_ns == stamp.st_mtime_ns

    try:
        with pytest.raises(GroupRefused):
            library.dedupe_group([keep, other], keep)
        assert library.count("trashed") == 0, "خرجت صورة من المكتبة بلا تطابق"
        assert target.exists()
    finally:
        library.close()


def test_a_file_changed_after_the_check_is_read_again_and_blocks_the_move(
    tmp_path: Path,
) -> None:
    library, keep, other = two_identical_photos(tmp_path)
    assert library.verify_duplicate_group([keep, other]).ok
    changed = bytearray((tmp_path / "Data" / other).read_bytes())
    changed[-1] ^= 0xFF
    (tmp_path / "Data" / other).write_bytes(bytes(changed))

    try:
        with pytest.raises(GroupRefused) as raised:
            library.dedupe_group([keep, other], keep)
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
