"""«بلا مصغرة»: رقم واحد للادّعاء الواحد، من القرص لا من عمود في الفهرس.

الشريحة والشعار يقولان الشيء نفسه على الشاشة نفسها: كم صورة بلا مصغرة. وكان
الشعار يعدّ من الفهرس (عمود thumb غير فارغ) والشريحة تعدّ من القرص (ملف
المصغرة موجود؟). فمصغرة حُذفت من الكاش من خارج التطبيق تعطي رقمين في اللحظة
نفسها — قيس: الشريحة «3 صور» والشعار «صورتان».
والقرص هو الصادق: من لا ملف مصغرة له لا مصغرة له، وعمود يقول غير ذلك ادّعاء
عن ملف غير موجود. والثاني أن الرقم حين يصل بعد القياس يُبلَّغ للشريط، وإلا
بقي الرقمان يفترقان حتى أول تحديث آخر.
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
    for name, colour in (
        ("p1.jpg", (200, 40, 40)),
        ("p2.jpg", (40, 200, 40)),
        ("p3.jpg", (40, 40, 200)),
    ):
        Image.new("RGB", (200, 150), colour).save(folder / name, quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def stop_the_worker(app, monkeypatch) -> None:
    """العامل الحقيقي قد يبقى حياً بعد stop، و«جاري» تُقاس من الخيط. الحالة
    المقيسة هنا هي المتوقفة، فتُحقن صراحةً، ويُقاس أنها وقعت من نصّ الشعار."""
    monkeypatch.setattr(type(app.thumbs), "running", property(lambda self: False))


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
    raise AssertionError(f"لا تحذير فيه «{start}»: {[alert_said(a, '') for a in []]}")


def test_a_thumb_deleted_from_disk_is_counted_the_same_in_both_places(
    tmp_path: Path, monkeypatch
) -> None:
    app, library = build(tmp_path)
    try:
        stop_the_worker(app, monkeypatch)
        # ملفات المصغرات تُحذف من القرص، والفهرس ما زال يقول لها مصغرة:
        # الحالة التي يعطي فيها المصدران رقمين.
        for thumb in library.thumbs_dir.rglob("*"):
            if thumb.is_file():
                thumb.unlink()
        index_count = library.summary_counts()["pending"]
        disk_count = len(library.paths_without_thumbnail(verify_disk=True))
        assert disk_count > index_count, (
            f"المصدران متفقان ({disk_count} و{index_count})، فالاختبار لا يقيس ما يزعم"
        )

        app._start_missing_thumbs_count()
        app._rebuild_alerts()

        chip = app._no_thumb_label()
        said = alert_said(app, "بلا مصغرة")
        assert "التجهيز متوقف" in said, f"لم تُحقن الحالة المتوقفة: {said}"
        assert f"({disk_count} صور" in chip, chip
        assert str(disk_count) in said, f"الشعار يخالف الشريحة: {chip} / {said}"
        assert str(index_count) not in said, f"الشعار ما زال يعدّ من الفهرس: {chip} / {said}"
    finally:
        library.close()


def test_the_count_reaching_the_screen_rebuilds_the_strip(tmp_path: Path, monkeypatch) -> None:
    """الرقم الصادق حين يصل يُبلَّغ للشريط، بلا انتظار تحديث آخر."""
    app, library = build(tmp_path)
    try:
        stop_the_worker(app, monkeypatch)
        for thumb in library.thumbs_dir.rglob("*"):
            if thumb.is_file():
                thumb.unlink()
        disk_count = len(library.paths_without_thumbnail(verify_disk=True))
        # الحقنة تُقرأ والشريط لا يرى نسخة قديمة: هكذا يُقاس أن الشريط يقرأ
        # `_missing_count` فعلاً. (نسخة قديمة تجعل الشريط يعيد الحساب بنفسه،
        # وهو ما يقيسه الاختبار التالي.)
        app._missing_count = 999
        app._missing_count_version = library.write_version
        app._rebuild_alerts()
        assert "999" in alert_said(app, "بلا مصغرة"), "الحقنة لم تقع"

        app._start_missing_thumbs_count()

        assert app._missing_count == disk_count
        said = alert_said(app, "بلا مصغرة")
        assert str(disk_count) in said, said
        assert "999" not in said, f"بقي الرقم القديم في الشريط: {said}"
    finally:
        library.close()
