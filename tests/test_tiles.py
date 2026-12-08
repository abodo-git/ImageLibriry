"""فهرس البلاطات: 84 بلاطة لكل صورة، والبحث يجد القصاصة ويترك الشبيه اللوني.

القاعدة التي تحرسها هذه الاختبارات: المنطقة قد تكون الصورة كلها أو ربعها،
والبحث يجب أن يعيد الصورة الصحيحة في الحالتين، وألا يعيد صورة تشبهها في
متوسط اللون ولا تشبهها في البنية.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

import tiles
from core import Library


def patterned(seed: int, size: tuple[int, int] = (600, 400)) -> Image.Image:
    """صورة بنية واضحة: خطوط ومربعات بإزاحات تختلف بالبذرة."""
    image = Image.new("RGB", size, (18 + seed * 7 % 60, 40, 90))
    draw = ImageDraw.Draw(image)
    width, height = size
    for index in range(6):
        left = (seed * 37 + index * 91) % width
        top = (seed * 53 + index * 67) % height
        draw.rectangle(
            [left, top, left + 60 + index * 20, top + 40 + index * 14],
            fill=((index * 40 + seed * 11) % 256, (index * 70) % 256, (200 - index * 20) % 256),
        )
    for index in range(0, width, 40 + seed * 3 % 30):
        draw.line([(index, 0), (width - index, height)], fill=(230, 210, 40), width=3)
    return image


@pytest.fixture()
def library(tmp_path: Path) -> Library:
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    for seed in range(4):
        patterned(seed).save(tmp_path / "Data" / f"photo-{seed}.jpg", quality=92)
    opened = Library(root=tmp_path, scan_now=False)
    opened.scan()
    while opened.fill_missing_thumbs(50):
        pass
    yield opened
    opened.close()


def test_every_photo_gets_eighty_four_tiles(library: Library) -> None:
    assert tiles.tile_count() == 84
    index = tiles.TileIndex(library)
    done, remaining = index.index_all()
    assert done == 4
    assert remaining == 0
    assert index.count() == 4 * 84
    assert index.photos() == 4


@pytest.mark.parametrize("level", [0, 1, 2, 3])
def test_a_crop_at_any_level_finds_its_own_photo(library: Library, level: int) -> None:
    """قصاصة بطول حدّ البلاطة نفسها، في موضع من مواضع المستوى نفسه."""
    index = tiles.TileIndex(library)
    index.index_all()
    source = patterned(2)
    width, height = source.size
    box = tiles.pixel_box(tiles.level_boxes(tiles.LEVELS[level])[0], width, height)
    matches = index.search(source.crop(box), limit=4)
    assert matches, f"لم يجد البحث صورة لمنطقة من المستوى {level}"
    assert matches[0].rel_path.endswith("photo-2.jpg")
    assert matches[0].correlation >= tiles.VERIFY_R


def test_a_region_between_two_levels_is_not_claimed(library: Library) -> None:
    """حدّ التصميم مكتوب كسلوك: المستويات 100/50/33/25% لا ما بينها.

    منطقة تغطي 80% من الصورة ليست بلاطة في أي مستوى، فلا تُنسب إلى صورة.
    هذا ما يجب أن تقوله الواجهة للمستخدم (أصغر منطقة ربع الصورة، وكبيرة
    جداً تُقرّب لأقرب مستوى)، لا أن تُخمّن الصورة.
    """
    index = tiles.TileIndex(library)
    index.index_all()
    source = patterned(2)
    width, height = source.size
    region = source.crop(
        (round(0.1 * width), round(0.1 * height), round(0.9 * width), round(0.9 * height))
    )
    matches = index.search(region, limit=4)
    assert not [match for match in matches if match.rel_path.endswith("photo-2.jpg")]


def test_a_photo_with_the_same_colours_but_other_structure_is_not_returned(
    library: Library, tmp_path: Path
) -> None:
    index = tiles.TileIndex(library)
    index.index_all()
    # صورة زرقاء بقعة واحدة، تشبه متوسط ألوان photo-2 ولا تشبه بنيتها.
    flat = Image.new("RGB", (600, 400), (18 + 2 * 7 % 60, 40, 90))
    matches = index.search(flat, limit=4)
    assert not [match for match in matches if match.rel_path.endswith("photo-2.jpg")]


def test_a_flat_region_is_reported_flat_not_searched() -> None:
    assert tiles.region_is_flat(Image.new("RGB", (60, 60), (120, 130, 140)))
    assert not tiles.region_is_flat(patterned(1).resize((60, 60)))


def test_a_changed_photo_is_reindexed(library: Library, tmp_path: Path) -> None:
    index = tiles.TileIndex(library)
    index.index_all()
    assert index.pending() == []
    target = tmp_path / "Data" / "photo-1.jpg"
    patterned(9).save(target, quality=92)
    library.scan()
    assert index.pending() == ["photo-1.jpg"]
    index.index_all()
    assert index.pending() == []


def test_pearson_rejects_what_dhash_accepts() -> None:
    left = patterned(3)
    right = Image.new("RGB", left.size, (40, 60, 90))
    assert tiles.pearson(left, right) < tiles.VERIFY_R
    assert tiles.pearson(left, left) == pytest.approx(1.0, abs=1e-6)


def test_a_drag_of_the_whole_photo_beats_the_half_that_matches_better(library: Library) -> None:
    """نصف الصورة يطابق بارتباط أعلى قليلاً من كلها، والكلّ هو ما اختاره المستخدم.

    مسار الطبقة يرسل عدّة مقاطع من السحب نفسه، فأفضل ارتباط كان يقع على النصف
    ويُعلن «50%» لسحبٍ يطابق الصورة كلها. بين المتقاربين، الأكبر حصةً يفوز.
    """
    index = tiles.TileIndex(library)
    index.index_all()
    source = patterned(2)
    half = source.crop(
        (source.width // 4, source.height // 4, source.width * 3 // 4, source.height * 3 // 4)
    )
    matches = index.search_many([source, half], limit=4)
    assert matches
    best = matches[0]
    assert best.rel_path.endswith("photo-2.jpg")
    assert best.level == 0, f"المستوى الفائز {best.level} بدل الصورة كاملة"
    assert best.percent == 100


def test_an_exact_drag_reports_the_whole_photo_not_half(library: Library) -> None:
    """سحب يطابق الصورة تماماً يقول «الصورة كاملة»، لا النصف.

    البصمة الكاملة تكون أبعد من بصمة النصف في بعض الصور، فلو حُفظ أفضل
    ثلاثة مواضع عموماً لخرجت البلاطة الكاملة من التحقق وأُعلن النصف فائزاً.
    """
    index = tiles.TileIndex(library)
    index.index_all()
    source = patterned(2)
    matches = index.search(source, limit=4)
    assert matches
    best = matches[0]
    assert best.rel_path.endswith("photo-2.jpg")
    assert best.level == 0, f"المستوى الفائز {best.level} بدل الصورة كاملة"
    assert best.percent == 100
    assert best.correlation >= 0.99


def test_a_library_past_the_old_cap_is_searched_to_the_end(library: Library) -> None:
    """لا سقف: مطابقة ترتيبها بعد 96 تُقارن وتُوجد، والمكتبة تُبحث كلها.

    كان التحقق يقف عند 96 مرشحاً (limit×4)، فمكتبة أكبر من ذلك لا تُبحث كلها:
    صورة حقيقية ترتيبها 101 في الفهرسة لا تُفتح أبداً. هنا 120 صورة شبيهة
    البصمة تُقارن قبل الهدف، والهدف الأخير.
    """
    index = tiles.TileIndex(library)
    index.index_all()
    query = patterned(2)
    target = "photo-2.jpg"
    value = tiles.to_db(tiles.dhash(query))
    db = index._db()
    with db:
        db.execute("DELETE FROM tiles")
        for step in range(120):
            # بصمة أقرب إلى الاستعلام من بصمة الهدف: الترتيب يضعها كلها قبله.
            close = tiles.to_db(tiles.dhash(query) ^ (1 << (step % 60)))
            db.execute(
                "INSERT INTO tiles(rel_path, level, pos, hash) VALUES(?, ?, ?, ?)",
                (f"decoy-{step}.jpg", 0, 0, close),
            )
        db.execute(
            "INSERT INTO tiles(rel_path, level, pos, hash) VALUES(?, ?, ?, ?)",
            (target, 0, 0, value ^ 0b111111111111),
        )
    seen: list[str] = []
    original = tiles.TileIndex._verify

    def recording(self, regions, rel_path, hits, **kwargs):
        seen.append(rel_path)
        return original(self, regions, rel_path, hits, **kwargs)

    tiles.TileIndex._verify = recording
    try:
        found = index.search_many([query], limit=4)
    finally:
        tiles.TileIndex._verify = original
    assert target in seen, f"الهدف لم يُقارن: {len(seen)} صورة فقط"
    assert [match.rel_path for match in found] == [target]


def test_verification_prefers_the_stored_thumbnail_over_the_original(library: Library) -> None:
    """المصغرة الكاملة تُقرأ للتحقق، فلا يُفتح الأصل إلا إذا لم تكف."""
    index = tiles.TileIndex(library)
    index.index_all()
    fit = library.fit_thumbnail_path_for("photo-2.jpg")
    patterned(2).resize((480, 320)).save(fit, "JPEG", quality=90)
    opened: list[str] = []
    original = tiles._open_rgb

    def recording(path, *args, **kwargs):
        opened.append(Path(path).name)
        return original(path, *args, **kwargs)

    tiles._open_rgb = recording
    try:
        image = index._verify_source("photo-2.jpg", [(0, 0, 0, 0)])
    finally:
        tiles._open_rgb = original
    assert opened and opened[0].endswith(".fit.jpg"), opened
    assert image is not None and image.size == (480, 320)


def test_a_cropped_thumbnail_is_not_used_for_verification(library: Library) -> None:
    """مصغرة مقصوصة تزحزح كل بلاطة: تُرفض ويُقرأ الأصل بدلها."""
    index = tiles.TileIndex(library)
    index.index_all()
    fit = library.fit_thumbnail_path_for("photo-2.jpg")
    square = Image.new("RGB", (400, 400), (10, 10, 10))
    square.save(fit, "JPEG", quality=90)
    opened: list[str] = []
    original = tiles._open_rgb

    def recording(path, *args, **kwargs):
        opened.append(Path(path).name)
        return original(path, *args, **kwargs)

    tiles._open_rgb = recording
    try:
        image = index._verify_source("photo-2.jpg", [(0, 0, 0, 0)])
    finally:
        tiles._open_rgb = original
    assert opened and opened[0] == "photo-2.jpg", opened
    assert image is not None and image.size == (600, 400)
