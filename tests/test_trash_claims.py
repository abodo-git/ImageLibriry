"""السلة تقول ما فيها فعلاً: صفٌّ بلا ملف ليس صورة تُستعاد.

شاشة السلة تُبنى من صفوف الفهرس، وملف أحدها قد يُحذف من خارج البرنامج. وكان
الصفّ يُعرض بجانب زرّ «استعادة» يعطي «ملف السلة غير موجود»، وتحت سطر يقول إن
صور السلة «لم تُحذف من القرص بعد». والعدد يُقرأ من القرص عند كل فتح، لا من
ذاكرة مفتاحها ``write_version``: الحذف من خارج البرنامج لا يغيّرها.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def trash_one(tmp_path: Path) -> tuple[Library, Path]:
    path = tmp_path / "Data" / "a" / "2026-09-01_101010.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), (30, 90, 160)).save(path)
    library = Library(root=tmp_path, scan_now=False)
    library.scan()
    library.trash(library.entries["a/2026-09-01_101010.jpg"])
    moved = list((tmp_path / "Trash").rglob("*.jpg"))
    assert len(moved) == 1
    return library, moved[0]


class FakePage:
    """صفحة تسجّل ما عُرض عليها، فتُقاس نافذة السلة بلا شاشة."""

    def __init__(self) -> None:
        self.dialogs: list = []

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        self.dialogs.pop()

    def update(self) -> None:
        pass


def screen_with_dialog(library: Library):
    from ui.trash import TrashScreen

    screen = object.__new__(TrashScreen)
    screen.library = library
    screen.page = FakePage()
    screen._toast = lambda *a, **k: None
    screen._error = lambda *a, **k: None
    screen.show_library = lambda: None
    screen._trash_dialog()
    return screen, screen.page.dialogs[-1]


def texts_of(control) -> list[str]:
    """كل نصّ ظاهر في النافذة، أياً كان عمقه."""
    found: list[str] = []
    value = getattr(control, "value", None)
    if isinstance(value, str):
        found.append(value)
    for attr in ("content", "controls", "actions", "title", "text", "label"):
        child = getattr(control, attr, None)
        if child is None:
            continue
        for item in child if isinstance(child, list) else [child]:
            if isinstance(item, str):
                found.append(item)
            else:
                found.extend(texts_of(item))
    return found


def test_a_row_whose_file_is_gone_is_not_offered_for_restore(tmp_path: Path) -> None:
    library, moved = trash_one(tmp_path)
    try:
        moved.unlink()
        state = library.trash_state()
        assert (state.rows, state.restorable, state.lost) == (
            1,
            0,
            ["a/2026-09-01_101010.jpg"],
        ), state

        _screen, dialog = screen_with_dialog(library)
        shown = texts_of(dialog)
        assert "استعادة" not in shown, "زرّ استعادة لملف ذهب"
        assert any("ذهب ملفها من القرص" in text for text in shown), shown
        assert any("2026-09-01_101010" in text for text in shown), shown
        # ولا يُقال إن صور السلة كلها ما زالت على القرص.
        assert not any(
            text == "الصور هنا خارج المكتبة ولم تُحذف من القرص بعد." for text in shown
        )
        # وصفّها يبقى قابلاً للحذف النهائي، وإلا بقي في الفهرس بلا مخرج.
        assert "حذف نهائي" in shown
    finally:
        library.close()


def test_a_healthy_trash_still_offers_restore_and_says_the_plain_line(
    tmp_path: Path,
) -> None:
    library, _moved = trash_one(tmp_path)
    try:
        assert library.trash_state().restorable == 1
        _screen, dialog = screen_with_dialog(library)
        shown = texts_of(dialog)
        assert "استعادة" in shown
        assert "الصور هنا خارج المكتبة ولم تُحذف من القرص بعد." in shown
        assert not any("ذهب ملفها" in text for text in shown)
    finally:
        library.close()


def test_the_trash_state_reads_the_disk_and_not_a_cached_version(tmp_path: Path) -> None:
    """حذف من خارج البرنامج لا يمرّ على الفهرس: لا مخزون يُسأل، بل قرص."""
    library, moved = trash_one(tmp_path)
    try:
        assert library.trash_state().restorable == 1
        moved.unlink()  # لا كتابة في الفهرس هنا، فالنسخة لا تتغيّر
        assert library.trash_state().restorable == 0
        assert library.trash_state().lost == ["a/2026-09-01_101010.jpg"]
    finally:
        library.close()
