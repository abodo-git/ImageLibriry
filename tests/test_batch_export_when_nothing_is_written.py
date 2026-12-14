"""تصدير جماعي لم يُكتب منه ملف واحد: السطر يبدأ بالفشل لا بعدد صفر.

كان السطر يقول «صُدّرت لا صور، وتعذّرت 3 صور: … — …»: جملة تبدأ بما لم يقع،
وفعلها لا يوافق معدوده («تعذّرت 3 صور»)، والسبب مدفون في آخرها. ومن صُدّر له
صفر لا يحتاج أن يقرأ أنه صُدّر؛ يحتاج أن يعرف أيّ صورة تعذّرت ولماذا.

والحالة الأخرى تبقى كما كانت: ما كُتب يُقال أولاً، ثم ما تعذّر.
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


def build(tmp_path: Path, names: tuple[str, ...]) -> tuple[object, Library]:
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for name in names:
        Image.new("RGB", (200, 150), (30, 90, 160)).save(folder / name)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def export_and_read(app) -> str:
    entries = list(app.library.all_entries())
    app.selected = {entry.rel_path: entry for entry in entries}
    app._batch_export(None)
    said = [
        dialog.content.value
        for dialog in app.page.dialogs
        if isinstance(dialog, (ft.SnackBar, ft.AlertDialog))
        and isinstance(getattr(dialog, "content", None), ft.Text)
    ]
    return said[-1] if said else ""


def test_the_line_starts_with_the_failure_when_nothing_was_written(
    tmp_path: Path,
) -> None:
    app, library = build(tmp_path, ("IMG_0001.jpg", "IMG_0002.jpg", "IMG_0003.jpg"))
    try:
        for entry in library.all_entries():
            entry.path.unlink()

        said = export_and_read(app)

        assert "صُدّرت" not in said, f"السطر يقول إنه صُدّر شيء: {said}"
        assert said.startswith("تعذّر تصدير 3 صور"), said
        # أيّ الصور تُسمّى أولاً يعتمد على ترتيب الشبكة، وهو يختلف بين نظام
        # وآخر: يُقاس أن اسماً من الثلاثة مذكور، لا اسم بعينه.
        assert any(name in said for name in ("IMG_0001", "IMG_0002", "IMG_0003")), (
            f"لم تُسمَّ الصورة: {said}"
        )
        assert "ملفها غائب من القرص" in said, f"لم يُقل السبب: {said}"
    finally:
        library.close()


def test_a_partial_batch_still_says_what_was_written_first(tmp_path: Path) -> None:
    app, library = build(tmp_path, ("IMG_0001.jpg", "IMG_0002.jpg"))
    try:
        first = sorted(library.all_entries(), key=lambda e: e.rel_path)[0]
        first.path.unlink()

        said = export_and_read(app)

        assert said.startswith("صُدّرت صورة واحدة"), said
        # الغائبة تُتخطّى ولا تُعدّ فاشلة: الفشل كان يوحي بمحاولة وقعت.
        assert "تُخطّيت صورة واحدة" in said, said
        assert "ملفها غائب من القرص" in said, said
        assert "IMG_0001" in said or "IMG_0002" in said, said
    finally:
        library.close()
