"""العدد الكلي في إعادة القراءة مُثبَّت من البدء، وإن تغيّرت المكتبة يُقال.

قيس قبل الإصلاح: الحوار قال «العدد يعني ما قُرئ من صور الفهرس» فقط، ولم يقل إن
المقام ثابت؛ وفي النهاية لم يقل شيئاً إن تغيّر عدّ المكتبة في أثناء القراءة.
ومقام يتحرك تحت عين القارئ بلا كلمة هو كذب بأبطأ صيغة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, ScanReport


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with(tmp_path: Path, count: int = 3) -> Library:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(1, count + 1):
        Image.new("RGB", (120, 90), (index * 40, 20, 30)).save(folder / f"p{index}.jpg")
    return Library(root=tmp_path, scan_now=True)


def texts(control) -> list[str]:
    found: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if isinstance(node, ft.Text) and node.value:
            found.append(node.value)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and child is not node:
                stack.append(child)
    return found


def test_the_dialog_says_the_total_is_fixed_at_the_start(
    tmp_path: Path, monkeypatch
) -> None:
    library = library_with(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        # القراءة نفسها تُلغى: المقيس نصّ الحوار قبل أن يُغلق.
        monkeypatch.setattr(app, "_rescan_now", lambda *a, **k: None)
        app._rescan_from_disk(None)
        dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))
        said = " ".join(texts(dialog))
        assert "يُثبَّت من لحظة البدء" in said, said
    finally:
        library.close()


def test_a_library_that_changed_during_the_read_is_said_once(tmp_path: Path) -> None:
    library = library_with(tmp_path)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        # القراءة رأت ثلاثاً، والمكتبة الآن اثنتان: صورة ذهبت في أثناء القراءة.
        library.entries["a/p3.jpg"].path.unlink()
        library.scan()
        app._finish_rescan(ScanReport(checked=3, planned=3), "")
        said = page.dialogs[-1].content.value
        assert "كانت 3 صور في البدء" in said, said
        assert "صارت صورتان في النهاية" in said, said

        # وحين لا يتغيّر شيء، لا تُقال الجملة.
        page.dialogs.clear()
        app._finish_rescan(ScanReport(checked=2, planned=2), "")
        said = page.dialogs[-1].content.value
        assert "في البدء" not in said, said
    finally:
        library.close()
