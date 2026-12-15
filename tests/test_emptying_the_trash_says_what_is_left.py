"""قاعدة: تفريغ السلة يقول ما بقي فيها، بعدد، في الحالين.

قيس قبل الإصلاح: الفشل كان يقول «حُذف نهائياً صورة واحدة، وتعذّر صورة واحدة:
«اسم» — سبب» ولا يقول إن الواحدة ما زالت في السلة، ولا كم بقي فيها؛ والإيقاف
كان يقول «والباقي في السلة» بلا عدد. ومن قرأ «حُذف 1 وتعذّر 1» لا يعرف أين
ذهبت الواحدة، فيحسبها ذهبت مع الأولى.

والمقيس هنا: العدد الذي في الجملة هو عدد ما في السلة فعلاً، مقروءاً منها لا
محسوباً من الفرق.
"""

from __future__ import annotations

import errno
from pathlib import Path

from test_file_buttons import build, filled_button, last_snack

from core import TrashEmptyReport


def trash_all(library) -> None:
    for entry in library.all_entries():
        library.trash(entry)


def test_a_failed_empty_says_what_is_still_in_the_trash(
    tmp_path: Path, monkeypatch
) -> None:
    app, page, library = build(tmp_path)
    try:
        trash_all(library)
        victim = library.trashed_entries()[0]
        real_purge = library.purge

        def flaky(entry):
            if entry.rel_path == victim.rel_path:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_purge(entry)

        monkeypatch.setattr(library, "purge", flaky)
        app._trash_dialog()
        filled_button(page.dialogs[-1]).on_click(None)
        filled_button(page.dialogs[-1]).on_click(None)

        # الحقنة وقعت: صورة واحدة بقيت في السلة فعلاً.
        assert len(library.trashed_entries()) == 1
        said = last_snack(page).content.value
        assert "تعذّر" in said and victim.name in said, said
        assert "والباقي في السلة: صورة واحدة" in said, said
        assert "أعد الإفراغ ليكمل" in said, said
    finally:
        app.thumbs.stop()
        library.close()


def test_a_finished_empty_does_not_talk_about_a_rest(tmp_path: Path) -> None:
    """سلة فرغت لا يُقال فيها «والباقي»: الرقم يظهر حين يكون هناك باقٍ فقط."""
    app, page, library = build(tmp_path)
    try:
        trash_all(library)
        app._trash_dialog()
        filled_button(page.dialogs[-1]).on_click(None)
        filled_button(page.dialogs[-1]).on_click(None)

        assert library.trashed_entries() == []
        said = last_snack(page).content.value
        assert "حُذفت نهائياً: صورتان" in said, said
        assert "الباقي في السلة" not in said, said
    finally:
        app.thumbs.stop()
        library.close()


def test_a_stopped_empty_counts_what_is_left(tmp_path: Path) -> None:
    app, page, library = build(tmp_path, photos=3)
    try:
        trash_all(library)
        first = library.trashed_entries()[0]
        library.purge(first)
        assert len(library.trashed_entries()) == 2

        said = app._empty_trash_result(
            TrashEmptyReport(deleted=1, planned=3, cancelled=True)
        )
        assert "أُوقف تفريغ السلة بعد صورة واحدة من 3" in said, said
        assert "والباقي في السلة: صورتان" in said, said
    finally:
        app.thumbs.stop()
        library.close()


def test_an_unreadable_trash_gives_no_number(tmp_path: Path, monkeypatch) -> None:
    """عدّ لم يقع لا يُنتج رقماً: ``None`` ليس صفراً، ولا يُخترع مكانه."""
    app, page, library = build(tmp_path)
    try:
        trash_all(library)

        def broken():
            raise RuntimeError("the index is locked")

        monkeypatch.setattr(library, "trashed_entries", broken)
        said = app._empty_trash_result(TrashEmptyReport(deleted=1, planned=2))
        assert "حُذفت نهائياً: صورة واحدة" in said, said
        assert "الباقي في السلة" not in said, said
    finally:
        app.thumbs.stop()
        library.close()
