"""قاعدة: بصمة اللون تُقرأ من المصغرة لا من الأصل.

قيس على 39 صورة حقيقية (1200x900) قبل التغيير: بصمة من الأصل وبصمة من
مصغرة 600 بكسل لنفس الصورة تفترقان 5.1 وسيطاً على شبكة 4x4، p90 8.1،
وأقصى 10.0 - أي نصف الحد الافتراضي. فخلط المصدرين يجعل نسخة معاد ضغطها
تبدو بعيدة، وهو عين ما شكا منه المستخدم: نتائج لا علاقة لها بالصورة.

والمصغرة أرخص: 0.83 مللي مقابل 6.03 لكل صورة (10,000 صورة: 8.3 ثانية
مقابل 60 ثانية)، وهي أيضاً ما يراه المستخدم في البطاقة.

ما يُقاس هنا: المصدر، وأن الترتيب مقصود (البصمة تصل مع المصغرة)، وأن صورة
بلا بصمة تقول إنها لم تُقَس، وأن بصمة قديمة من الأصل تُسقط مرة واحدة فقط.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image, ImageDraw
from test_rotate_batch import FakePage

import main as app_module
from core import (
    COLOUR_SOURCE_META,
    Library,
    colour_distance,
    colour_signature,
)


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def photo_with_edges(root: Path, name: str = "2026-09-01_101010.jpg") -> Path:
    """أطرافها خضراء ومركزها أحمر: المصغرة مربع من المركز، فالمصدران يفترقان."""
    path = root / "Data" / "d" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (360, 240), (20, 160, 40))
    draw = ImageDraw.Draw(image)
    draw.rectangle([60, 0, 300, 240], fill=(200, 30, 20))
    image.save(path, quality=92)
    return path


def walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def said(controls) -> str:
    texts: list[str] = []
    for control in controls:
        texts.extend(
            node.value for node in walk(control) if isinstance(node, ft.Text)
        )
    return " ".join(texts)


def test_the_signature_comes_from_the_thumbnail(tmp_path: Path) -> None:
    photo = photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None and thumb.exists()
        assert library.colour_of(entry.rel_path) == colour_signature(thumb)
        # والمسافة عن بصمة الأصل كبيرة، فالمصدر ليس الأصل
        assert colour_distance(colour_signature(thumb), colour_signature(photo)) > 15
    finally:
        library.close()


def test_the_backfill_reads_the_thumbnail_not_the_original(tmp_path: Path) -> None:
    """الحساب الخلفي هو ما يمرّ على مكتبة قائمة، فمصدره المصغرة أيضاً.

    أول صياغة لهذا الملف لم تقسه: الاختبار الأول يمرّ عبر ensure_thumbnail
    الذي يمرّر مسار المصغرة بيده، فبقي أخضر حتى حين رُدّ
    colour_source_path إلى الأصل. هذا الاختبار يمرّ على الحساب الخلفي وحده.
    """
    photo = photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None and thumb.exists()
        library.conn.execute("UPDATE items SET colour = NULL")
        library.conn.commit()
        assert library.fill_missing_colours() == 1
        stored = library.colour_of(entry.rel_path)
        assert stored == colour_signature(thumb), "الحساب الخلفي قرأ الأصل"
        assert stored != colour_signature(photo)
    finally:
        library.close()


def test_a_photo_with_no_thumbnail_is_read_from_the_original(tmp_path: Path) -> None:
    """البديل المسموح: صورة بلا مصغرة تُقرأ من أصلها، لا تبقى بلا بصمة."""
    photo = photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    try:
        entry = library.all_entries()[0]
        assert library.colour_of(entry.rel_path) is None
        assert library.fill_missing_colours() == 1
        assert library.colour_of(entry.rel_path) == colour_signature(photo)
    finally:
        library.close()


def test_a_new_photo_gets_its_signature_when_its_thumbnail_is_made(
    tmp_path: Path,
) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    photo_with_edges(incoming)
    (tmp_path / "lib").mkdir()
    library = Library(root=tmp_path / "lib", scan_now=False)
    try:
        library.import_folder(incoming)
        entry = library.all_entries()[0]
        assert library.colour_of(entry.rel_path) is None, "حُسبت عند الإضافة"
        assert library.fill_missing_thumbs() >= 1
        thumb = library.thumbnail_path_for(entry.rel_path)
        assert thumb.exists()
        assert library.colour_of(entry.rel_path) == colour_signature(thumb)
    finally:
        library.close()


def test_a_crop_moves_the_signature_with_the_thumbnail(tmp_path: Path) -> None:
    """القصّ يغيّر ما يراه المستخدم، فتتبعه البصمة لا تبقى على القديم."""
    photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        before = library.colour_of(entry.rel_path)
        assert before is not None
        library.make_thumbnail(entry, (0.0, 0.0, 0.35, 1.0))
        after = library.colour_of(entry.rel_path)
        assert after is not None and after != before
    finally:
        library.close()


def blocks_photo(root: Path, folder: str, name: str) -> Path:
    """نصف أحمر ونصف أزرق: تدويره ربع دورة يبدّل التخطيط الذي تقيسه الشبكة."""
    path = root / "Data" / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (400, 200))
    for x in range(400):
        for y in range(200):
            image.putpixel((x, y), (210, 40, 40) if x < 200 else (40, 40, 200))
    image.save(path, quality=95)
    return path


def test_a_rotation_moves_the_signature_with_the_thumbnail(tmp_path: Path) -> None:
    """التدوير يغيّر ما يراه المستخدم، فتتبعه البصمة.

    القياس هنا على ما يراه المستخدم: صورة قريبة لونياً من مرجع، ثم تُدوَّر
    ربع دورة فتصير بعيدة عنه 88.34 بحدّ 10.0 للتطبيق - أي تخرج من «تشبه
    هذه». ببصمة قديمة تبقى المسافة 0.0 فتبقى معروضة كأنها تشبهه.
    """
    blocks_photo(tmp_path, "r", "2026-09-07_101010.jpg")
    blocks_photo(tmp_path, "t", "2026-09-08_101010.jpg")
    reference_rel = "r/2026-09-07_101010.jpg"
    library = Library(root=tmp_path, scan_now=True)
    try:
        entries = {entry.rel_path: entry for entry in library.all_entries()}
        for entry in entries.values():
            library.ensure_thumbnail(entry)
        target_entry = entries["t/2026-09-08_101010.jpg"]
        before = library.colour_of(target_entry.rel_path)
        assert before is not None
        assert target_entry.rel_path in [
            path for path, _ in library.similar_by_colour(reference_rel)
        ]

        library.rotate_entry(target_entry, 1)

        after = library.colour_of(target_entry.rel_path)
        fresh = colour_signature(
            library.colour_source_path(target_entry.rel_path), library.colour_grid()
        )
        assert after is not None and fresh is not None
        assert after == fresh, "البصمة لا تصف المصغرة الجديدة"
        assert after != before, "البصمة بقيت على ما كان قبل التدوير"
        assert target_entry.rel_path not in [
            path for path, _ in library.similar_by_colour(reference_rel)
        ], "الصورة المدوّرة ما زالت تُعرض شبيهة بصورة لم تعد تشبهها"
    finally:
        library.close()


def test_a_backfill_does_not_overwrite_a_signature_written_meanwhile(
    tmp_path: Path, monkeypatch
) -> None:
    """المرور الخلفي يملأ فراغاً ولا يكتب فوق بصمة كُتبت في الأثناء.

    القصّ يعيد بناء المصغرة ويكتب بصمتها. المرور الخلفي كان قد اختار الصفّ
    لأنه بلا بصمة، ثم كتب بصمة المصغرة القديمة مكانها: الصورة تخرج من
    مجموعتها الصحيحة (قيس 86.3 بحدّ 10.0) ولا يعيدها شيء، لأن الصفّ يقول إن
    له بصمة.
    """
    blocks_photo(tmp_path, "t", "2026-09-13_101010.jpg")
    library = Library(root=tmp_path, scan_now=True)
    try:
        entry = library.all_entries()[0]
        library.ensure_thumbnail(entry)
        library.conn.execute("UPDATE items SET colour = NULL")
        library.conn.commit()
        assert library.colour_of(entry.rel_path) is None

        import core as core_module

        real = core_module.colour_signature_with_reason
        state = {"cropped": False}

        def crop_lands_mid_backfill(path, grid=4):
            signature, error = real(path, grid)
            if not state["cropped"]:
                state["cropped"] = True
                library.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
            return signature, error

        monkeypatch.setattr(
            core_module, "colour_signature_with_reason", crop_lands_mid_backfill
        )
        filled = library.fill_missing_colours()
        monkeypatch.setattr(
            core_module, "colour_signature_with_reason", real
        )

        assert state["cropped"] is True, "لم يقع القصّ في أثناء المرور"
        stored = library.colour_of(entry.rel_path)
        fresh = colour_signature(
            library.colour_source_path(entry.rel_path), library.colour_grid()
        )
        assert stored is not None and fresh is not None
        assert stored == fresh, "كتب المرور الخلفي بصمة المصغرة القديمة"
        assert filled == 0, "عُدّت بصمة لم يكتبها المرور الخلفي"
    finally:
        library.close()


def test_a_signature_from_the_original_is_dropped_once(tmp_path: Path) -> None:
    """ترقية المكتبة: بصمة من الأصل تُلغى مرة واحدة، لا في كل إقلاع."""
    photo = photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    entry = library.all_entries()[0]
    library.conn.execute(
        "UPDATE items SET colour = ? WHERE rel_path = ?",
        (colour_signature(photo), entry.rel_path),
    )
    library.conn.execute("DELETE FROM meta WHERE key = ?", (COLOUR_SOURCE_META,))
    library.conn.commit()
    library.close()

    reopened = Library(root=tmp_path, scan_now=True)
    try:
        assert reopened.colour_of(entry.rel_path) is None, "بصمة قديمة بقيت"
        reopened.fill_missing_colours()
        filled = reopened.colour_of(entry.rel_path)
        assert filled is not None
    finally:
        reopened.close()

    again = Library(root=tmp_path, scan_now=True)
    try:
        assert again.colour_of(entry.rel_path) == filled, "أُسقطت في كل إقلاع"
    finally:
        again.close()


def test_the_link_window_says_the_signature_is_not_computed(
    tmp_path: Path,
) -> None:
    """بلا بصمة لا يعني «لا شيء يشبهها»: القسم يقول إن المقارنة لم تحدث بعد."""
    photo_with_edges(tmp_path)
    library = Library(root=tmp_path, scan_now=True)
    instance = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    instance.thumbs.stop()
    try:
        entry = library.all_entries()[0]
        library.conn.execute("UPDATE items SET colour = NULL")
        library.conn.commit()
        assert library.colour_of(entry.rel_path) is None
        said_text = said(instance._similar_in_link(entry))
        assert "لم تُحسب" in said_text
        assert "أقرب الصور لوناً" in said_text
    finally:
        instance.thumbs.stop()
        library.close()
