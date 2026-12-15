"""قاعدة: إيقاف وقع قبل أول صورة يُقال، ولا يُسكت عنه.

قيس قبل الإصلاح: من ضغط «إيقاف» قبل أن تبدأ الصورة الأولى لم يرَ شيئاً بعدها.
الحوار يُغلق (وفيه كانت كلمة «جارٍ الإيقاف»)، والتقرير يصل بـ``done`` فارغ،
فيمرّ المسار من ``if not report.done: return`` بلا سطر — والزرّ الذي لا أثر له
يُقرأ كأنه لا يعمل.

والمقيس شيئان: أن هذا التقرير يقع فعلاً (نداء النواة بإيقاف من أول لحظة)، وأن
الشاشة تقول شيئاً حين يصلها.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_batch_actions_skip_a_vanished_file import build, select_all, texts


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    """صفحة الاختبار لا ترسم: تحديث عنصر بلا صفحة يرفع، والقياس على الجملة."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def test_the_core_reports_a_stop_before_the_first_photo(tmp_path: Path) -> None:
    """التقرير الذي كان يُسكت الشاشة موجود فعلاً، لا افتراضاً في الاختبار."""
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        assert len(entries) == 3

        rotate = library.rotate_entries(entries, should_stop=lambda: True)
        assert rotate.cancelled is True
        assert rotate.done == []
        assert rotate.rotated == 0

        trashed = library.trash_entries(entries, should_stop=lambda: True)
        assert trashed.cancelled is True
        assert trashed.done == []
        assert library.trashed_entries() == []
    finally:
        library.close()


def test_a_stopped_rotate_says_it_stopped_before_anything(
    tmp_path: Path, monkeypatch
) -> None:
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        stopped = library.rotate_entries(entries, should_stop=lambda: True)
        select_all(app, library)
        monkeypatch.setattr(library, "rotate_entries", lambda *a, **k: stopped)

        app._batch_rotate(None)

        said = " ".join(texts(page.dialogs[-1]))
        assert "أُوقف التدوير قبل أن يبدأ" in said, said
        assert "لم تُدوَّر صورة" in said, said
        assert "ولم يتغيّر شيء" in said, said
        # ولم يتغيّر شيء فعلاً: الصور ما زالت كما كانت.
        assert [entry.rotate for entry in library.all_entries()] == [
            entry.rotate for entry in entries
        ]
    finally:
        library.close()


def test_a_stopped_delete_says_it_stopped_before_anything(
    tmp_path: Path, monkeypatch
) -> None:
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        stopped = library.trash_entries(entries, should_stop=lambda: True)
        select_all(app, library)
        monkeypatch.setattr(library, "trash_entries", lambda *a, **k: stopped)

        app._batch_delete(None)
        dialog = next(d for d in page.dialogs if isinstance(d, ft.AlertDialog))

        def label(control) -> str:
            content = getattr(control, "content", None)
            return content if isinstance(content, str) else getattr(content, "value", "")

        confirm = next(control for control in dialog.actions if label(control) == "حذف")
        confirm.on_click(None)

        said = " ".join(texts(page.dialogs[-1]))
        assert "أُوقف الحذف قبل أن يبدأ" in said, said
        assert "لم تُنقل صورة إلى السلة" in said, said
        assert library.trashed_entries() == []
    finally:
        library.close()
