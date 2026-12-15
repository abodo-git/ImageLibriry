"""تحذير فشل المصغرات كان يقول جملته مرتين.

قيس (21:43) بنداء الدالة نفسها لا بقراءة السطور: ``_thumb_failure_message``
تُنهي الجملة بـ«ولم يحذف البرنامج صورة منها»، والمنادي في شريط التحذير يضيف
الجملة نفسها بعدها. فيقرأ صاحب المكتبة:

    تعذّر تجهيز المصغرات: صورة واحدة. أول سبب: … ولم يحذف البرنامج صورة منها.
    ولم يحذف البرنامج صورة منها.

والجملة المكرّرة ليست تفصيلاً زائداً: هي أول ما يقرأه من عيب، فيظنّ الشريط
يُعيد نفسه لخلل فيه. والفحص هنا يقيس الشريط المرسوم لا الدالة وحدها، لأن العيب
كان في المنادي.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library

CLAUSE = "ولم يحذف البرنامج صورة منها"


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def alert_text(alert) -> str:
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
    return " ".join(texts)


def test_the_thumb_failure_alert_says_its_clause_once(tmp_path: Path) -> None:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    Image.new("RGB", (120, 90), (30, 120, 200)).save(folder / "p.jpg")
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        library.record_thumb_failure("a/p.jpg", "cannot identify image file")
        # الشاشة تقرأ الخريطة عند بناء نفسها، والحالة هنا بعد البناء.
        app._thumb_failures = library.thumb_failure_map()
        app._rebuild_alerts()

        said = [alert_text(alert) for alert in app._alerts_area.controls]
        alert = next(text for text in said if "تعذّر تجهيز المصغرات" in text)
        assert alert.count(CLAUSE) == 1, alert
        # والسبب يُقال بالعربية: التحذير بلا سبب يترك صاحبه بلا خطوة تالية.
        assert "الملف ليس صورة يمكن قراءتها" in alert, alert
    finally:
        library.close()
