"""قاعدة: زرّ «استعادة» في السلة يُقاس على الملف الذي يعود، لا على رسالة.

كان `_apply_restore` مقيسًا وهو صحيح، والزرّ الذي يوصله لم يُضغط في اختبار قط.
وفي هذا الزرّ ثلاثة أخطاء ممكنة، كلها صامتة: أن تُستعاد صورة أخرى (الالتقاط في
حلقة)، وأن يُكتب فوق ملف أخذ الاسم في أثناء غياب الصورة، وأن يُقال «استُعيدت»
بلا استعادة.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage
from test_windows_paths import same_file

import main as app_module
from core import Library


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def build(tmp_path: Path, photos: int = 2):
    root = tmp_path / "lib"
    colors = [(10, 20, 30), (200, 40, 40), (30, 200, 60)]
    for index in range(photos):
        make_image(
            root / "Data" / "a" / f"2026-05-0{index + 1}_101010.jpg", colors[index]
        )
    library = Library(root=root, scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    return app, page, library


def walk(control) -> list:
    found, stack = [], [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attribute in ("content", "controls", "actions"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found


def row_button(dialog, name: str, label: str) -> ft.TextButton:
    """زرّ في الصفّ الذي يحمل هذا الاسم، لا أول زرّ في الحوار."""
    for node in walk(dialog):
        if isinstance(node, ft.Row):
            texts = [child.value for child in node.controls if isinstance(child, ft.Text)]
            if name in texts:
                for child in node.controls:
                    if isinstance(child, ft.TextButton) and child.content == label:
                        return child
    raise AssertionError(f"لا زرّ «{label}» في صفّ «{name}»")


def last_snack(page) -> ft.SnackBar:
    """آخر رسالة عابرة: بعد الاستعادة يُعاد فتح السلة، فآخر حوار ليس الرسالة."""
    for dialog in reversed(page.dialogs):
        if isinstance(dialog, ft.SnackBar):
            return dialog
    raise AssertionError("لا رسالة عابرة في الصفحة")


def test_the_row_button_restores_that_photo_and_not_its_neighbour(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        wanted = entries[1]
        wanted_bytes = wanted.path.read_bytes()
        wanted_rel = wanted.rel_path
        for entry in entries:
            library.trash(entry)

        app._trash_dialog()
        row_button(page.dialogs[-1], wanted.name, "استعادة").on_click(None)

        assert library.count("trashed") == 1, "استُعيد أكثر من صورة أو أقلّ"
        restored = library.row(wanted_rel)
        assert restored is not None and restored["status"] == "ok", (
            "الصورة التي ضُغط زرّها لم تعد"
        )
        assert (tmp_path / "lib" / "Data" / wanted_rel).read_bytes() == wanted_bytes
        assert "تمت استعادة" in last_snack(page).content.value
    finally:
        app.thumbs.stop()
        library.close()


def test_restoring_where_the_name_is_taken_does_not_write_over_it(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path, photos=1)
    try:
        entry = library.all_entries()[0]
        original_bytes = entry.path.read_bytes()
        rel_path = entry.rel_path
        library.trash(entry)

        # ملف آخر أخذ الاسم في أثناء غياب الصورة: ليس لها، ولا يُمسّ.
        squatter = tmp_path / "lib" / "Data" / rel_path
        make_image(squatter, (7, 7, 7))
        squatter_bytes = squatter.read_bytes()
        assert squatter_bytes != original_bytes

        app._trash_dialog()
        row_button(page.dialogs[-1], entry.name, "استعادة").on_click(None)

        assert squatter.read_bytes() == squatter_bytes, "كُتب فوق ملف أخذ الاسم"
        taken = library.row(rel_path)
        assert taken is None or taken["status"] != "ok", "الصفّ عاد إلى مسار ليس له"
        # الصفّ الذي عاد يُوجد بالحالة لا ببناء اسم: بناء الاسم في الاختبار
        # يفرض فاصلاً واحداً، ومسارات البرنامج تُقارن بـsame_file لا بكتابة.
        back = [
            row["rel_path"]
            for row in library.conn.execute(
                "SELECT rel_path FROM items WHERE status = 'ok'"
            )
        ]
        assert len(back) == 1, back
        assert not same_file(back[0], rel_path), f"عاد إلى المسار نفسه: {back[0]}"
        assert (tmp_path / "lib" / "Data" / back[0]).read_bytes() == original_bytes
        said = last_snack(page).content.value
        assert "لأن الاسم كان مشغولاً" in said, said
        assert Path(back[0]).name in said, f"الاسم الجديد لم يُقل: {said}"
    finally:
        app.thumbs.stop()
        library.close()


def test_a_restore_that_fails_says_why_and_writes_nothing(tmp_path: Path) -> None:
    app, page, library = build(tmp_path, photos=1)
    try:
        entry = library.all_entries()[0]
        library.trash(entry)
        # الحوار يُبنى والملف ما زال موجوداً، ثم يذهب بين الرسم والضغط: هذه هي
        # الحالة التي يبقى لها زرّ «استعادة» ويجب أن تقول لماذا لم تُستعد.
        # (حالة الملف الذاهب قبل فتح السلة صار لها سطر في الحوار بلا زرّ،
        # انظر tests/test_trash_claims.py.)
        app._trash_dialog()
        for trashed in library.trashed_entries():
            trashed.path.unlink()

        row_button(page.dialogs[-1], entry.name, "استعادة").on_click(None)

        said = last_snack(page).content.value
        assert "ملف السلة غير موجود" in said, said
        assert library.count("trashed") == 1, "الصفّ غادر السلة رغم أن الاستعادة فشلت"
        assert not any(
            path.is_file() for path in (tmp_path / "lib" / "Data").rglob("*.jpg")
        ), "ظهر ملف في Data رغم أن الاستعادة فشلت"
    finally:
        app.thumbs.stop()
        library.close()
