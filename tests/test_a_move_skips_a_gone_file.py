"""قاعدة: النقل يتخطّى الغائب ويقول، ولا يعدّه فاشلاً.

قيس قبل الإصلاح (15:00): نقل ثلاثة محدَّد أحدها ملفه غائب كان يقول
«نُقلت صورتان إلى «رحلة»، وتعذّرت صورة واحدة: p3 — اختفى الملف أو المجلد».
و«تعذّرت» توحي بمحاولة وقعت على ملف، والنقل لا يحتاج الملف أصلاً: الغائب لم
يُنقل ولم تُبذل فيه محاولة. وهي القاعدة نفسها في التدوير والتصدير والحذف
والقص: يُفصل قبل العمل، ويُقال بجملة التخطّي.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_batch_actions_skip_a_vanished_file import build, select_all, texts

from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def said(page) -> str:
    return " ".join(texts(page.dialogs[-1])) if page.dialogs else ""


def test_a_gone_file_is_skipped_not_counted_as_failed(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        victim = entries[0]
        victim.path.unlink()
        select_all(app, library)

        line = app._move_selection_to("رحلة")

        assert "نُقلت صورتان" in line, line
        assert "تعذّرت" not in line, f"الغائب عُدّ فاشلاً: {line}"
        assert GONE_FILE in line, line
        assert victim.name in line, line
        # والمقيس على القرص: الغائب لم يُنقل، والموجودان نُقلا.
        assert victim.rel_path in library.entries, "نُقل صفّ ملفه غائب"
        moved = [entry for entry in library.all_entries() if entry.rel_path.startswith("رحلة/")]
        assert len(moved) == 2, [entry.rel_path for entry in library.all_entries()]
    finally:
        library.close()


def test_nothing_present_says_so_and_announces_no_move(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        for entry in library.all_entries():
            entry.path.unlink()
        select_all(app, library)

        line = app._move_selection_to("رحلة")

        assert line == "", f"سطر نجاح بلا نقل: {line}"
        assert GONE_FILE in said(page), said(page)
        assert "3" in said(page), said(page)
        assert "نُقلت" not in said(page), said(page)
        assert "رحلة" not in library.categories(), library.categories()
    finally:
        library.close()


def test_the_dialog_does_not_toast_an_empty_line(tmp_path: Path) -> None:
    """الطريق الذي يسلكه المستخدم: الحوار. لا رسالة عابرة فارغة بعده."""
    app, page, library = build(tmp_path)
    try:
        for entry in library.all_entries():
            entry.path.unlink()
        select_all(app, library)

        app._batch_move_to_category(None)
        dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))
        dropdown = next(c for c in dialog.content.controls if isinstance(c, ft.Dropdown))
        dropdown.value = "رحلة"
        confirm = next(
            action
            for action in dialog.actions
            if isinstance(action, ft.FilledButton) and action.content == "نقل"
        )
        confirm.on_click(None)

        snacks = [item for item in page.dialogs if isinstance(item, ft.SnackBar)]
        assert snacks, "لم تُقل كلمة بعد الضغط"
        assert all(item.content.value.strip() for item in snacks), [
            item.content.value for item in snacks
        ]
        assert GONE_FILE in said(page), said(page)
    finally:
        library.close()
