"""التاريخ بلا ساعة: يُقال تاريخاً، ولا يُدّعى منتصف ليل.

منتصف الليل و"وقت مجهول" كانا يُخزَّنان ويُعرضان بالشكل نفسه (00:00)، فيقرأ
المستخدم ساعة لا نعرفها.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from core import Library, format_date, format_date_ltr, parse_timestamp_parts


def make_image(path: Path, color=(20, 40, 60)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (400, 300), color).save(path)
    return path


@pytest.fixture
def library(tmp_path: Path):
    opened = Library(root=tmp_path, scan_now=False)
    yield opened
    opened.close()


def test_parse_reports_whether_a_time_was_there() -> None:
    date_only = parse_timestamp_parts("2026-05-01_02262")
    assert date_only is not None
    assert date_only[0] == datetime(2026, 5, 1)
    assert date_only[1] is False

    with_time = parse_timestamp_parts("2026-05-01_143005")
    assert with_time is not None
    assert with_time[0] == datetime(2026, 5, 1, 14, 30, 5)
    assert with_time[1] is True

    assert parse_timestamp_parts("لا تاريخ هنا") is None


def test_display_drops_the_clock_when_the_time_is_unknown() -> None:
    date = datetime(2026, 5, 1)
    assert format_date(date, time_known=False) == "2026-05-01"
    assert "·" not in format_date(date, time_known=False)
    assert format_date(date, time_known=True) == "2026-05-01 · 00:00"
    assert "·" in format_date_ltr(date, time_known=True)


def test_a_date_only_filename_keeps_its_time_unknown(library: Library, tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01.jpg")
    library.scan()
    entry = library.query_page(0, 5)[0]
    assert entry.time_known is False
    assert "·" not in entry.display_date
    assert entry.display_date.startswith("2026-05-01")


def test_a_filename_with_a_time_keeps_its_clock(library: Library, tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_143005.jpg")
    library.scan()
    entry = library.query_page(0, 5)[0]
    assert entry.time_known is True
    assert "14:30" in entry.display_date


def test_adding_a_photo_without_a_time_does_not_invent_one(
    library: Library, tmp_path: Path
) -> None:
    source = make_image(tmp_path / "incoming.jpg")
    entry = library.add_image(
        source, "صورة", datetime(2026, 5, 1), time_known=False,
        date_source="user",
    )
    assert entry.time_known is False
    assert "000000" not in entry.rel_path
    assert entry.rel_path.endswith("2026-05-01.jpg")
    assert "·" not in entry.display_date

    # الوصف المخزَّن يحمل العلم، فإعادة الفتح لا تعود إلى 00:00
    reopened = Library(root=library.root, scan_now=False)
    try:
        stored = reopened.query_page(0, 5, None, "صورة")[0]
        assert stored.time_known is False
    finally:
        reopened.close()


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """تحديث عنصر تحكم لا معنى له في صفحة اختبار — ويُعاد بعد الاختبار.

    كان إسناداً مباشراً بلا إعادة، فيبقى في العملية كلها ويصمت أخطاء تحديث
    حقيقية في اختبارات تعمل بعده.
    """
    import flet as ft

    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def test_the_card_shows_no_clock_for_an_unknown_time(tmp_path: Path) -> None:
    """ما يراه المستخدم: سطر التاريخ على البطاقة بلا ساعة موهومة."""
    import flet as ft
    from test_ui_flows import FakePage

    import main as app_module

    make_image(tmp_path / "Data" / "d" / "2026-05-01.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        instance.show_library()
        labels: list[str] = []
        stack = [instance.root]
        while stack:
            node = stack.pop()
            if isinstance(node, ft.Text):
                labels.append(node.value)
            content = getattr(node, "content", None)
            if content is not None and not isinstance(content, str):
                stack.append(content)
            for child in getattr(node, "controls", None) or []:
                stack.append(child)
        dates = [text for text in labels if text.strip("\u200e").startswith("2026-05-01")]
        assert dates, "لا سطر تاريخ على البطاقة"
        assert all("·" not in text for text in dates)
    finally:
        library.close()
