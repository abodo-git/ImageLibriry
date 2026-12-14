"""أسماء الملفات التي يكتبها التطبيق صالحة على كل نظام، لا على لينكس وحده.

مفتاح المعاينة كان يحمل ":" (حجم:تجزئة)، وهو محرف يمنع ويندوز، فكانت
المعاينة لا تُكتب على جهازه إطلاقاً، بينما يُكتب الملف هنا ويبقى الفحص
أخضر.

مولّدات الأسماء دوال نقية على النصوص، فتُفحص كنصوص: لا مجلد مؤقت، ولا اسم
ملف لا يستطيع هذا النظام تمثيله.

ملاحظة لمن يعدّل الاختبار على ويندوز: NTFS لا يرفض ":" في اسم الملف، بل
يكتب ملفاً باسم ما قبل النقطتين ويضع ما بعده في تيار بديل (alternate data
stream). فلا الكتابة ترفع استثناءً، ولا يوجد ملف بالاسم المطلوب، والمكتبة
تظهر فارغة. لذلك يُفحص وجود الملف نفسه قبل المتابعة، لا نجاح الكتابة.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from core import (
    RESERVED_NAMES,
    Library,
    card_file_name,
    export_file_name,
    is_safe_file_name,
    preview_file_name,
    preview_key,
    safe_file_name,
    thumb_file_name,
)

HOSTILE_PATHS = [
    "d/صورة:01*02.jpg",
    "d/a<b>c.jpg",
    "d/x|y?.jpg",
    'd/quote".jpg',
    "d/back\\slash.jpg",
    "d/tab\tname.jpg",
    "d/ trailing space.jpg",
    "d/dot at end.",
    "d/CON.jpg",
    "d/nul",
    "d/COM1.png",
    "d/" + "ط" * 200 + ".jpg",
]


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


def test_every_generated_name_is_safe_without_touching_a_disk() -> None:
    """القاعدة على النصوص وحدها: اسم الأصل لا يصلح، وكل مولَّد منه يصلح."""
    for rel_path in HOSTILE_PATHS:
        thumb = thumb_file_name(rel_path)
        card = card_file_name(thumb, "deadbeef12")
        prefix = preview_key(rel_path, 3, -12.5, "12342:97dd5bf2e167")
        preview = preview_file_name(prefix, "00fe9937e0")
        exported = export_file_name(Path(rel_path).stem, ".jpg")
        for name in (thumb, card, preview, exported):
            assert is_safe_file_name(name), (rel_path, name)
        # بصمة فيها ":" لا تُدخل النقطتين إلى الاسم
        assert ":" not in prefix
        # الاسم يبقى مميّزاً: مصغرتان لمسارين مختلفين لا تتفقان
        assert thumb != thumb_file_name(rel_path + "x")
        # والبصمة تبقى في الاسم: بطاقة مختلفة المحتوى باسم مختلف
        assert card != card_file_name(thumb, "cafebabe34")
        # والتصدير يحمل امتداده، والاسم البديل عند التكرار كذلك
        assert exported.endswith(".jpg")
        assert is_safe_file_name(export_file_name(Path(rel_path).stem, ".jpg", 2))


def test_a_name_this_system_cannot_hold_becomes_an_index_key_only(tmp_path: Path) -> None:
    """اسم لا يستطيع هذا النظام تمثيله يصل إلى مسار الإضافة: ماذا يفعل به؟

    الجواب: يُحفظ كما جاء للعرض، والملف الذي يكتبه التطبيق يُسمّى من تاريخ
    الصورة، فيبقى الاسم على القرص صالحاً على كل نظام. هذا هو السؤال الحقيقي،
    ويُسأل بلا حاجة إلى ملف يحمل الاسم المستحيل.
    """
    from datetime import datetime

    source = tmp_path / "incoming.jpg"
    Image.new("RGB", (64, 64), (10, 20, 30)).save(source)
    root = tmp_path / "lib"
    root.mkdir()
    library = Library(root=root)
    try:
        entry = library.add_image(
            source,
            "صورة:01*02.jpg",
            datetime(2026, 8, 6, 10, 10, 10),
            date_source="name",
        )
        # الاسم للعرض والفهرس، لا لاسم الملف
        assert entry.name == "صورة:01*02.jpg"
        assert is_safe_file_name(entry.path.name), entry.path.name
        assert entry.path.is_file()
    finally:
        library.close()


# استثناء صريح لا فحص وقت التشغيل: NTFS لا يرفض ":" بل يكتب ملفاً باسم ما
# قبل النقطتين ويضع الباقي في تيار بديل، فكل فحص لوجوده يجيب "نعم" بطريقة
# أخرى. النظام المعلن هنا معروف، والفحص الذي يحاول اكتشافه يُخطئ دائماً.
@pytest.mark.skipif(
    os.name == "nt",
    reason="NTFS لا يرفض ':' بل يكتب ما بعده تياراً بديلاً، فلا وجود لملف بهذا الاسم",
)
def test_a_photo_from_another_system_keeps_its_artifacts_safe(tmp_path: Path) -> None:
    """صورة وصلت من نظام آخر باسم لا يستطيع هذا النظام تمثيله.

    الاسم موجود على القرص الذي جاء منه، والتطبيق لم يخترعه؛ الذي يخصّه هو
    الأسماء التي يولّدها منه. هذا الاختبار يمشي على مسار القرص كاملاً، وهو
    لنظام يستطيع تمثيل الاسم؛ أما ما يفعله التطبيق بالاسم نفسه فيُفحص في
    الاختبار السابق، على كل نظام.
    """
    data = tmp_path / "Data" / "d"
    data.mkdir(parents=True)
    hostile = "صورة:01*02.jpg"
    target = data / hostile
    Image.new("RGB", (640, 480), (30, 60, 90)).save(target)
    assert target.is_file()
    library = Library(root=tmp_path)
    try:
        entries = library.all_entries()
        assert entries, "الصورة لم تُفهرس مع أن الاسم صار موجوداً على القرص"
        entry = entries[0]
        thumb = library.ensure_thumbnail(entry)
        assert thumb is not None
        card = entry.card_path
        assert card is not None
        preview = library.preview_path(entry)
        exported = library.export_entry(entry)

        produced = [thumb, card, preview, exported]
        produced += [path for path in library.thumbs_dir.rglob("*") if path.is_file()]
        produced += [path for path in library.edited_dir.rglob("*") if path.is_file()]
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
