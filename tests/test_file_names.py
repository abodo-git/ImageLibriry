"""أسماء الملفات التي يكتبها التطبيق صالحة على كل نظام، لا على لينكس وحده.

مفتاح المعاينة كان يحمل ":" (حجم:تجزئة)، وهو محرف يمنع ويندوز، فكانت
المعاينة لا تُكتب على جهازه إطلاقاً، بينما يُكتب الملف هنا ويبقى الفحص
أخضر. الاختبار هنا يفحص الاسم نفسه، فيسقط على لينكس أيضاً.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import (
    RESERVED_NAMES,
    Library,
    is_safe_file_name,
    safe_file_name,
)


def test_the_predicate_rejects_what_windows_forbids() -> None:
    forbidden = [
        "a:b.jpg",
        "a*b.jpg",
        "a?b.jpg",
        'a"b.jpg',
        "a<b.jpg",
        "a>b.jpg",
        "a|b.jpg",
        "a/b.jpg",
        "a\\b.jpg",
        "a\x00b.jpg",
        "a\x1fb.jpg",
        "trailing.",
        "trailing ",
        " leading.jpg",
        "",
        ".",
        "..",
        "x" * 200,
    ]
    for name in forbidden:
        assert not is_safe_file_name(name), name
    for reserved in RESERVED_NAMES:
        assert not is_safe_file_name(reserved)
        assert not is_safe_file_name(f"{reserved}.jpg")
        assert not is_safe_file_name(reserved.lower())
    for name in ["صورة.jpg", "a-b.jpg", "12342-97dd.jpg", "07-Dec-2026", "x" * 100]:
        assert is_safe_file_name(name), name


def test_the_sanitizer_turns_a_stamp_into_a_name() -> None:
    assert safe_file_name("12342:97dd.jpg") == "12342-97dd.jpg"
    assert safe_file_name("a*b?c.jpg") == "a-b-c.jpg"
    assert safe_file_name("name. ") == "name"
    assert safe_file_name("CON.jpg") == "_CON.jpg"
    assert safe_file_name("") == "ملف"
    long_name = safe_file_name("ط" * 300 + ".jpg")
    assert is_safe_file_name(long_name)
    assert long_name.endswith(".jpg")
    for raw in ["a:b.jpg", "CON", "x" * 300, "", "a\x00b", "صورة:01*02.jpg"]:
        assert is_safe_file_name(safe_file_name(raw)), raw


def test_every_name_the_app_writes_is_safe(tmp_path: Path) -> None:
    """صورة اسمها يحمل محارف يمنعها ويندوز: كل ما يولّده التطبيق منها صالح."""
    data = tmp_path / "Data" / "d"
    data.mkdir(parents=True)
    Image.new("RGB", (640, 480), (30, 60, 90)).save(data / "صورة:01*02.jpg")
    library = Library(root=tmp_path)
    try:
        entry = library.all_entries()[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        card = entry.card_path
        assert card is not None
        preview = library.preview_path(entry)
        exported = library.export_entry(entry)

        produced = [thumb, card, preview, exported]
        produced += [path for path in library.thumbs_dir.rglob("*") if path.is_file()]
        produced += [path for path in library.edited_dir.rglob("*") if path.is_file()]
        assert produced
        for path in produced:
            assert is_safe_file_name(path.name), path
    finally:
        library.close()


def test_a_category_name_must_be_a_safe_directory_name(tmp_path: Path) -> None:
    (tmp_path / "Data").mkdir()
    library = Library(root=tmp_path)
    try:
        # التصنيف المتداخل مقصود: الشرطة المائلة تفصل مجلدات، لا اسم واحد
        assert library.create_category("طبيعة/جبال") == "طبيعة/جبال"
        for bad in ["a:b", "a*b", "a?b", "CON", "NUL", "نهاية."]:
            with pytest.raises(ValueError):
                library.create_category(bad)
    finally:
        library.close()
