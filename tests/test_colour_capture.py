"""البحث بالالتقاط صار البحث اللوني: نفس المقياس ونفس الخيارات كالمقترحات.

القاعدة: ما يعرضه قسم «أقرب الصور لوناً» في التفاصيل هو نفسه ما يعرضه
الالتقاط، لأن الاثنين يقرآن الدالة نفسها، والحدّ هو ما يفرّق بينهما.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

import capture
from core import Library, colour_distance, colour_signature, colour_signature_of

LAYOUT = capture.Layout([capture.Monitor(0, 0, 1600, 1000)])


@pytest.fixture()
def library(tmp_path: Path):
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    # ثلاث صور: الأساس، وقريبة منه لونياً، وبعيدة عنه
    base = Image.new("RGB", (800, 600), (200, 60, 60))
    near = Image.new("RGB", (800, 600), (200, 70, 65))
    far = Image.new("RGB", (800, 600), (40, 90, 200))
    for name, image in (("base.jpg", base), ("near.jpg", near), ("far.jpg", far)):
        image.save(tmp_path / "Data" / name, quality=95)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(10):
        pass
    lib.fill_missing_colours()
    yield lib
    lib.close()


def _capture(lib: Library, image: Image.Image, threshold: float):
    return capture.capture_colour(
        LAYOUT,
        capture.Rect(100, 100, image.width, image.height),
        lib,
        threshold=threshold,
        grabber=lambda _rect, shot=image: shot,
    )


def test_a_whole_photo_capture_returns_that_photo_first(library) -> None:
    """التقاط صورة كاملة يعيدها هي أولاً، لا مجرد «شيء ما». """
    lib = library
    photo = Image.open(lib.data_dir / "base.jpg").convert("RGB")
    found = _capture(lib, photo, 10.0)
    assert found.matches, "التقاط صورة في المكتبة يجب أن يجدها"
    assert found.matches[0][0] == "base.jpg"
    assert found.matches[0][1] <= 1.0


def test_the_threshold_decides_what_is_kept(library) -> None:
    """حدّ 10 يضم القريبة، وحدّ 2 يترك الأساس وحدها."""
    lib = library
    photo = Image.open(lib.data_dir / "base.jpg").convert("RGB")
    wide = {name for name, _distance in _capture(lib, photo, 10.0).matches}
    narrow = {name for name, _distance in _capture(lib, photo, 2.0).matches}
    assert "base.jpg" in wide and "near.jpg" in wide
    assert "near.jpg" not in narrow
    assert "base.jpg" in narrow


def test_the_capture_list_and_the_details_list_agree(library) -> None:
    """الاثنان يقرآن الدالة نفسها: نفس العضو ونفس المسافة لنفس البذرة والحدّ."""
    lib = library
    from_details = lib.similar_by_colour("base.jpg", threshold=10.0, limit=12)
    photo = Image.open(lib.data_dir / "base.jpg").convert("RGB")
    from_capture = _capture(lib, photo, 10.0).matches
    # الالتقاط لا يعرف «الصورة الأم» فتُستبعد: هو يبحث ببصمة، لا عن جار لصورة
    # مختارة، فالصورة الملتقطة نفسها تظهر أولاً بمسافة صفر ثم جيرانها.
    assert [name for name, _d in from_capture] == ["base.jpg"] + [
        name for name, _d in from_details
    ]
    for (a, da), (b, db) in zip(from_capture[1:], from_details, strict=True):
        assert a == b and abs(da - db) < 1e-9


def test_the_captured_region_is_scored_with_the_same_signature(library) -> None:
    """بصمة الالتقاط هي بصمة الصورة نفسها: لا مقياس ثانٍ يُخترع."""
    lib = library
    photo = Image.open(lib.data_dir / "base.jpg").convert("RGB")
    stored = colour_signature(lib.data_dir / "base.jpg")
    assert colour_signature_of(photo) == stored
    assert colour_distance(colour_signature_of(photo), stored) == 0.0
