"""كل عدّاد في الشاشة يُختار مصدره مرة واحدة، ويُقاس على الشيء الذي يعنيه.

العدّادان اللذان يفترقان في الشاشة نفسها أسوأ من رقم خاطئ: صاحبهما يفقد الثقة
في الاثنين. فهذه الاختبارات تُثبّت مصدر كل عدّاد وتقيس أنه هو:

- «الكل» = صفوف حالتها ok، ومجموع التصنيفات يساويه.
- «المفقودة» = صفوف حالتها missing.
- «بلا مصغرة» = القرص لا عمود thumb (يقيسه test_one_number_for_one_claim).
- «التكرارات» = المجموعات المعلنة السليمة، والفلتر يخفي أعضاءها إلا واحداً.
- «تاريخ مخمَّن» = الصور التي تاريخها مُخمَّن، والفلتر يُظهرها وحدها.
- «السلة» = صفوف حالتها trashed، وهو ما تعرضه السلة.
"""

from __future__ import annotations

import shutil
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


class Event:
    def __init__(self, value: bool) -> None:
        self.control = type("C", (), {"value": value, "label": None, "update": lambda self: None})()


def build(tmp_path: Path, names: tuple[tuple[str, tuple[int, int, int]], ...]):
    folder = tmp_path / "Data" / "a"
    folder.mkdir(parents=True)
    for name, colour in names:
        Image.new("RGB", (200, 150), colour).save(folder / name, quality=92)
    library = Library(root=tmp_path)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    return app, library


def grid(app) -> list[str]:
    names: list[str] = []
    stack = [app.list_area]
    while stack:
        node = stack.pop()
        data = getattr(node, "data", None)
        if isinstance(data, str) and data:
            names.append(data)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return names


def test_the_all_tile_equals_what_the_grid_shows_and_the_categories_add_up(
    tmp_path: Path,
) -> None:
    app, library = build(
        tmp_path,
        (
            ("p1.jpg", (200, 40, 40)),
            ("p2.jpg", (40, 200, 40)),
            ("p3.jpg", (40, 40, 200)),
        ),
    )
    try:
        library.entries["a/p2.jpg"].path.unlink()
        library.scan()
        summary = library.summary_counts()

        app._refresh_list(keep_position=False)

        assert summary["ok"] == 2
        assert summary["missing"] == 1
        assert len(grid(app)) == summary["ok"], "«الكل» لا يساوي ما في الشبكة"
        assert sum(library.category_counts().values()) == summary["ok"]
    finally:
        library.close()


def test_the_guessed_date_chip_equals_what_its_filter_shows(tmp_path: Path) -> None:
    app, library = build(
        tmp_path,
        (
            ("2026-01-02_030405.jpg", (200, 40, 40)),
            ("no-date.jpg", (40, 200, 40)),
        ),
    )
    try:
        guessed = library.paths_with_guessed_date()
        assert guessed == ["a/no-date.jpg"], guessed

        app._on_toggle_guessed_date(Event(True))

        assert sorted(grid(app)) == sorted(guessed), grid(app)
        # العدّاد يعدّ الصور بالعربية: «صورة واحدة» لا «1».
        assert app._guessed_date_label() == "تاريخ مخمَّن (صورة واحدة)", app._guessed_date_label()
    finally:
        library.close()


def test_the_duplicates_chip_counts_groups_and_the_filter_hides_the_extra_copies(
    tmp_path: Path,
) -> None:
    app, library = build(tmp_path, (("x1.jpg", (200, 40, 40)),))
    try:
        folder = library.data_dir / "a"
        for name in ("x2.jpg", "x3.jpg"):
            shutil.copy(folder / "x1.jpg", folder / name)
        Image.new("RGB", (200, 150), (40, 200, 40)).save(folder / "other.jpg")
        library.scan()
        library.conn.execute("INSERT INTO duplicate_groups(id) VALUES(1)")
        for name in ("x1.jpg", "x2.jpg", "x3.jpg"):
            stat = (folder / name).stat()
            library.conn.execute(
                "INSERT INTO duplicate_members(group_id, rel_path, size, mtime) VALUES(1, ?, ?, ?)",
                (f"a/{name}", stat.st_size, stat.st_mtime),
            )
        library.conn.commit()
        library.duplicate_groups = [["a/x1.jpg", "a/x2.jpg", "a/x3.jpg"]]
        state = library.duplicate_groups_state()
        assert len(state.intact) == 1

        assert app._dupe_count_text(state) == "1"
        assert "مجموعة" in app._dupe_tooltip(state), app._dupe_tooltip(state)

        app._refresh_list(keep_position=False)
        before = len(grid(app))
        app._on_toggle_duplicates(Event(True))
        after = len(grid(app))

        # الفلتر يخفي كل عضو إلا واحداً: العدد المخفي = أعضاء المجموعة - 1.
        assert before - after == 2, (before, after)
        assert before - after == sum(len(g) for g in state.intact) - len(state.intact)
    finally:
        library.close()


def test_the_trash_number_is_what_the_trash_holds(tmp_path: Path) -> None:
    app, library = build(
        tmp_path,
        (
            ("p1.jpg", (200, 40, 40)),
            ("p2.jpg", (40, 200, 40)),
        ),
    )
    try:
        library.trash(library.entries["a/p1.jpg"])

        assert library.count("trashed") == 1
        assert len(library.trashed_entries()) == 1
        app._refresh_list(keep_position=False)
        assert len(grid(app)) == library.summary_counts()["ok"] == 1
    finally:
        library.close()


def test_the_duplicate_chip_survives_a_member_leaving_to_the_trash(
    tmp_path: Path,
) -> None:
    """المجموعة تبقى مجموعة بعد أن يخرج عضو منها إلى السلة (قِيس 21:17)."""
    app, library = build(tmp_path, (("x1.jpg", (200, 40, 40)),))
    try:
        folder = library.data_dir / "a"
        for name in ("x2.jpg", "x3.jpg"):
            shutil.copy(folder / "x1.jpg", folder / name)
        library.scan()
        library.duplicate_groups = [["a/x1.jpg", "a/x2.jpg", "a/x3.jpg"]]

        library.trash(library.entries["a/x2.jpg"])
        app._refresh_list(keep_position=False)

        state = library.duplicate_groups_state()
        assert app._dupe_count_text(state) == "1", app._dupe_count_text(state)
        assert library.count("trashed") == 1
        # والشريحة تُقرأ بعد التغيير، لا قبله.
        texts = app._sidebar_cache[2]
        assert texts["trash"].value == "1", texts["trash"].value
    finally:
        library.close()


def test_the_guessed_chip_follows_a_date_corrected_from_the_detail(
    tmp_path: Path,
) -> None:
    """تصحيح تاريخ صورة يُخرجها من «مخمَّن» ويُبلَّغ للشريحة بلا إعادة بناء."""
    from datetime import datetime

    app, library = build(
        tmp_path,
        (
            ("2026-01-02_030405.jpg", (200, 40, 40)),
            ("no-date.jpg", (40, 200, 40)),
        ),
    )
    try:
        assert app._guessed_date_label() == "تاريخ مخمَّن (صورة واحدة)"

        library.set_date(
            library.entries["a/no-date.jpg"], datetime(2026, 3, 4, 5, 6, 7), source="user"
        )
        app._refresh_list(keep_position=False)

        assert app._guessed_date_label() == "تاريخ مخمَّن (لا صور)", app._guessed_date_label()
        assert library.paths_with_guessed_date() == []
    finally:
        library.close()


def test_a_category_count_follows_an_import_into_it(tmp_path: Path) -> None:
    app, library = build(tmp_path, (("p1.jpg", (200, 40, 40)),))
    try:
        before = library.category_counts().get("a")
        incoming = tmp_path / "outside" / "p2.jpg"
        incoming.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 150), (40, 40, 200)).save(incoming, quality=92)

        report = library.import_files([incoming], category="a")
        app._refresh_list(keep_position=False)

        assert report.added == 1
        after = library.category_counts().get("a")
        assert after == before + 1, (before, after)
        texts = app._sidebar_cache[2]
        assert texts["a"].value == str(after), texts["a"].value
        assert sum(library.category_counts().values()) == library.summary_counts()["ok"]
    finally:
        library.close()
