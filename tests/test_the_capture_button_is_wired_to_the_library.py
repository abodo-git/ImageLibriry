"""زرّ «التقاط»: الباب يصل بالطبقة، والاختيار يصل بالبحث.

قيس (19:07): `_on_capture` هو المعالج الوحيد الذي يصل إليه المستخدم وليس في أي
فحص — بعد استثناء ما أوقفه صاحبه (التكبير، وسجلّ الاختبار الذاتي). وهذه حارسة
تمرّ اليوم، لا عيبًا وجدته: تثبّت الوصلتين اللتين يمرّ بهما الزرّ.

الأولى: الزرّ يبني `CaptureFlow` على مكتبة التطبيق نفسه ويمرّر `on_pick` إلى
`_on_capture_pick` — لا دالة أخرى، ولا مكتبة أخرى.

والثانية: اختيار نتيجة يضبط الاستعلام ثم يُعيد رسم المكتبة، فيظهر في الشبكة
الاسم الذي اختاره، لا صفحة أولى كما كانت.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library
from ui import capture_flow


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def build(tmp_path: Path):
    root = tmp_path / "lib"
    folder = root / "Data" / "a"
    folder.mkdir(parents=True)
    for name in ("p.jpg", "q.jpg"):
        Image.new("RGB", (64, 48), (10, 20, 30)).save(folder / name)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    return app, page, library


def test_the_capture_button_builds_a_flow_on_this_library(tmp_path: Path, monkeypatch) -> None:
    app, page, library = build(tmp_path)
    made: list[capture_flow.CaptureFlow] = []

    class Recording(capture_flow.CaptureFlow):
        def start(self) -> None:  # لا نافذة ولا شاشة في الفحص: تُقاس الوصلة
            made.append(self)

    monkeypatch.setattr("ui.library.CaptureFlow", Recording)
    try:
        app._on_capture(None)

        assert len(made) == 1, made
        flow = made[0]
        assert flow.library is library, "الالتقاط بُني على مكتبة غير مكتبة التطبيق"
        assert flow.on_pick == app._on_capture_pick, "الاختيار لا يصل إلى بحث المكتبة"
    finally:
        library.close()


def test_choosing_a_result_searches_for_its_name(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        app.show_library()
        assert len(app.library.search(app.query)) == 2

        app._on_capture_pick("a/q.jpg")

        assert app.query == "q.jpg", app.query
        shown = library.search(app.query)
        assert [entry.name for entry in shown] == ["q"], [entry.name for entry in shown]
    finally:
        library.close()
