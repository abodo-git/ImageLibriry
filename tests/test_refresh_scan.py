"""تحديث المكتبة: يمشي في خيط، يُبلّغ عن تقدّمه، ويقبل الإيقاف.

زر التحديث هو أكثر ما يُضغط، وكان يفحص Data على خيط الرسم: مئة ألف صورة
تعني نافذة متجمدة بلا كلمة ولا مخرج.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_ui_flows import FakePage

import main as app_module
from core import Library, ScanReport


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (30, 20), color).save(path)
    return path


def test_a_scan_reports_progress_and_stops_between_photos(tmp_path: Path) -> None:
    for index in range(4):
        make_image(
            tmp_path / "Data" / "d" / f"2026-05-0{index + 1}_101010.jpg",
            color=(index * 20, 20, 30),
        )
    library = Library(root=tmp_path, scan_now=False)
    seen: list[tuple[int, int, str]] = []

    def progress(done: int, total: int, label: str) -> None:
        seen.append((done, total, label))

    added = library.scan(progress=progress, should_stop=lambda: len(seen) >= 2)

    report = library.last_scan
    assert report is not None
    assert report.cancelled is True
    assert report.checked == 2
    assert report.planned == 4
    assert added == 2
    assert seen[0][0] == 1 and seen[0][1] == 4 and seen[0][2].endswith(".jpg")
    library.close()


def test_the_refresh_button_says_where_it_stopped(tmp_path: Path) -> None:
    make_image(tmp_path / "Data" / "d" / "2026-05-01_101010.jpg")
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        def stopped_scan(*_args, **_kwargs) -> int:
            library.last_scan = ScanReport(planned=10, checked=3, cancelled=True)
            return 0

        library.scan = stopped_scan  # type: ignore[method-assign]
        instance._on_refresh(None)

        texts = [
            item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)
        ]
        assert any(
            "أُوقف الفحص بعد" in text and "3" in text and "10" in text for text in texts
        )
        assert any("أعد التحديث لإكمال الباقي" in text for text in texts)
    finally:
        instance.thumbs.stop()
        library.close()
