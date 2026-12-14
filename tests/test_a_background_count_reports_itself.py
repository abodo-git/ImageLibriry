"""عمل خلفي يغيّر عدداً يُبلّغ عنه بنفسه، لا بإعادة رسم لاحقة.

العامل يبني مصغرات في الخلف، والفهرس يتغيّر معه. وكان العدد المعروض «بلا
مصغرة» يُحسب فقط عند رسم الشبكة، فرقم قديم يبقى على الشاشة بعد أن ينتهي
العمل — والرقم القديم ليس كذباً تامًّا، لكنه كذب في اللحظة التي يُقرأ فيها،
وهي اللحظة الوحيدة التي تهمّ.

الاختبار يقيس الرقم بعد العمل بلا إعادة رسم يدوية: يُطلب تحديث الشريط وحده،
وهو ما يناديه العامل حين تصير مصغرة جاهزة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def build(tmp_path: Path):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for index in range(3):
        Image.new("RGB", (200, 150), (30 + index * 40, 90, 160)).save(
            folder / f"p{index}.jpg", quality=92
        )
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def alert_said(app, start: str) -> str:
    for alert in app._alerts_area.controls:
        texts: list[str] = []
        stack = [alert]
        while stack:
            node = stack.pop()
            if isinstance(node, ft.Text) and node.value:
                texts.append(node.value)
            for attr in ("content", "controls"):
                child = getattr(node, attr, None)
                if isinstance(child, list):
                    stack.extend(child)
                elif child is not None:
                    stack.append(child)
        said = " ".join(texts)
        if start in said:
            return said
    raise AssertionError(f"لا تحذير فيه «{start}»")


def test_building_thumbs_updates_the_number_without_a_repaint(
    tmp_path: Path, monkeypatch
) -> None:
    app, library = build(tmp_path)
    try:
        monkeypatch.setattr(type(app.thumbs), "running", property(lambda self: False))
        for thumb in library.thumbs_dir.rglob("*"):
            if thumb.is_file():
                thumb.unlink()
        library.conn.execute("UPDATE items SET thumb = NULL, card = NULL, fit = NULL")
        library.conn.commit()
        before = len(library.paths_without_thumbnail(verify_disk=True))
        assert before == 3, before
        app._start_missing_thumbs_count()
        app._rebuild_alerts()
        assert "3" in app._no_thumb_label(), app._no_thumb_label()
        assert "3" in alert_said(app, "بلا مصغرة")

        # العمل الخلفي نفسه: يبني المصغرات ويكتب في الفهرس.
        made = library.fill_missing_thumbs(50)
        assert made == 3, made
        after = len(library.paths_without_thumbnail(verify_disk=True))
        assert after == 0, after

        # ما يناديه العامل حين تصير مصغرة جاهزة: تحديث الشريط وحده، بلا
        # إعادة رسم الشبكة ولا نداء يدوي لحساب العدد.
        app._refresh_alerts()

        # العدّاد بالعربية: صفر يُقال «لا صور» لا «0».
        assert app._no_thumb_label() == "بلا مصغرة (لا صور)", app._no_thumb_label()
        assert "بلا مصغرة" not in " ".join(
            alert_said(alert, "") for alert in app._alerts_area.controls
        ), [alert_said(alert, "") for alert in app._alerts_area.controls]
    finally:
        library.close()
