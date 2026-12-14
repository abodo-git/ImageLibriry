"""القصّ لا يُردّ بصمت عندما تفشل كتابة الصفّ بعد حفظ المصغرة.

الملف مشتقّ، وإعادة بنائه تثق بالصفّ لا بالملف: `ensure_thumbnail` و
`rebuild_thumbnail` يطبّقان `entry.crop` و`entry.rotate` و`entry.angle` من
الصفّ. فإذا حُفظ ملف القصّ الجديد وبقي الصفّ على القصّ القديم، فأول إعادة بناء
تكتب القصّ القديم فوق الجديد: الصورة محفوظة، والقصّة تُفقد صامتة بعد أسبوع.

لذلك: محاولة ثانية للكتابة (قفل عابر)، وإن فشلت أيضاً يُحذف الملف الجديد كي
يتفق الاثنان فوراً ويظهر الخطأ في اللحظة.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


@pytest.fixture()
def library(tmp_path: Path):
    (tmp_path / "Data").mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1200, 800))
    for x in range(0, 1200, 40):
        for y in range(0, 800, 40):
            image.paste((x % 255, y % 255, 120), (x, y, x + 40, y + 40))
    image.save(tmp_path / "Data" / "big.jpg", quality=92)
    lib = Library(root=tmp_path, scan_now=True)
    while lib.fill_missing_thumbs(10):
        pass
    entry = next(iter(lib.entries.values()))
    yield lib, entry
    lib.close()


def _crop_ratio(path: Path) -> float:
    with Image.open(path) as picture:
        width, height = picture.size
    return round(width / height, 2)


def test_a_transient_write_failure_is_retried_once(library, monkeypatch) -> None:
    """فشل واحد عابر لا يُلغي قصّاً: المحاولة الثانية تنجح والقصّ يُحفظ."""
    lib, entry = library
    real_touch = lib._touch
    calls: list[int] = []

    def flaky_touch(rel_path, **fields):
        # نعدّ كتابة القصّ وحدها: `make_thumbnail` ينادي `_touch` بعدها لمسارات
        # أخرى (البصمة، البطاقة، اللون)، وتلك ليست موضع الاختبار.
        if "crop" not in fields:
            return real_touch(rel_path, **fields)
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real_touch(rel_path, **fields)

    monkeypatch.setattr(lib, "_touch", flaky_touch)
    output = lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

    # دليل على أن الحقن وقع وأن إعادة المحاولة جرت فعلاً.
    assert len(calls) == 2
    assert output.exists()
    assert lib.row(entry.rel_path)["crop"] is not None
    assert _crop_ratio(output) == 0.75


def test_a_second_failure_deletes_the_file_so_the_row_stays_the_truth(library, monkeypatch) -> None:
    """فشل الكتابة مرتين: الملف الجديد يُحذف، والصفّ يبقى على القصّ القديم، والخطأ يظهر."""
    lib, entry = library
    calls: list[int] = []

    real_touch = lib._touch

    def broken_touch(rel_path, **fields):
        if "crop" not in fields:
            return real_touch(rel_path, **fields)
        calls.append(1)
        raise RuntimeError("database is locked")

    monkeypatch.setattr(lib, "_touch", broken_touch)
    output = lib.thumbnail_path_for(entry.rel_path)

    with pytest.raises(RuntimeError):
        lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

    # حقنة واحدة لمحاولتين: الحقن وقع، وإعادة المحاولة جرت.
    assert len(calls) == 2
    # الملف الجديد لم يبقَ بجوار صفّ قديم.
    assert not output.exists()
    # الصفّ لم يتغيّر، والذاكرة كذلك: لا قصّ يُعرض ثم يختفي.
    assert lib.row(entry.rel_path)["crop"] is None
    assert entry.crop is None
    assert entry.thumb_path is not None
    assert not Path(entry.thumb_path).exists()


def test_regeneration_after_the_failure_uses_the_row(
    library, monkeypatch
) -> None:
    """إعادة التوليد بعد الفشل تنتج القصّ القديم باتساق، لا القصّ المفقود."""
    lib, entry = library
    real_touch = lib._touch

    # مرجع: مصغرة بلا قصّ، مبنية من الصفّ كما هو الآن.
    reference = lib.ensure_thumbnail(entry)
    assert reference is not None
    reference_bytes = reference.read_bytes()

    def broken_touch(rel_path, **fields):
        if "crop" not in fields:
            return real_touch(rel_path, **fields)
        raise RuntimeError("database is locked")

    monkeypatch.setattr(lib, "_touch", broken_touch)
    with pytest.raises(RuntimeError):
        lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))

    monkeypatch.undo()
    rebuilt = lib.ensure_thumbnail(entry)
    assert rebuilt is not None
    # القصّ الذي لم يُكتب لم يبقَ كملف: البناء من الصفّ يعطي المصغرة بلا قصّ.
    assert rebuilt.read_bytes() == reference_bytes

    # ضبط موجب: المقارنة نفسها تتغيّر حين يوجد قصّ محفوظ فعلاً، فلا تكون
    # المساواة أعلاه نتيجة أن المقارنة لا تقيس شيئاً.
    lib.make_thumbnail(entry, (0.0, 0.0, 0.5, 1.0))
    cropped_path = lib.thumbnail_path_for(entry.rel_path)
    cropped_bytes = cropped_path.read_bytes()
    assert cropped_bytes != reference_bytes
    cropped_path.unlink()
    regrown = lib.ensure_thumbnail(entry)
    assert regrown is not None
    assert regrown.read_bytes() == cropped_bytes
