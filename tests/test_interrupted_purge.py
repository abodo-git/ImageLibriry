"""قاعدة: الانقطاع في منتصف الحذف النهائي لا يترك صفًّا لا يُستعاد، ولا ادّعاءً.

`purge` يحذف الملف، ثم يسجّل الحذف، ثم يحذف الصفّ. فانقطاع بين الأول والثالث
يترك صفًّا في السلة بلا ملف: زرّ «استعادة» يعطي «ملف السلة غير موجود»، والتقرير
يقول إن الصورة مفقودة من السلة، والرسالة كانت تقول «ما بقي في السلة سليم».

الوجه الآخر: انقطاع قبل حذف الملف يترك الصورة في السلة تُستعاد فعلًا، فيجب أن
يُقال ذلك بدل أن يُدّعى أنها حُذفت.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def library_with_two_trashed(tmp_path: Path) -> tuple[Library, list]:
    for index in (1, 2):
        path = tmp_path / "lib" / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 30), (index * 60, 20, 30)).save(path)
    library = Library(root=tmp_path / "lib", scan_now=True)
    for entry in library.all_entries():
        library.trash(entry)
    return library, library.trashed_entries()


def test_a_file_gone_with_its_row_left_is_cleaned_and_said(tmp_path: Path) -> None:
    library, trashed = library_with_two_trashed(tmp_path)
    victim, survivor = trashed[0], trashed[1]
    survivor_rel = survivor.rel_path
    # الانقطاع: الملف ذهب، والسجلّ كُتب، والصفّ بقي.
    library.log_destructive(victim)
    victim.path.unlink()
    library.close()

    again = Library(root=tmp_path / "lib", scan_now=False)
    try:
        said = " ".join(again.notices)
        assert "لم يكتمل الحذف النهائي" in said, said
        assert "أُزيل صفّها من السلة" in said, said

        rels = [entry.rel_path for entry in again.trashed_entries()]
        assert victim.rel_path not in rels, "بقي صفّ لا ملف له في السلة"
        assert rels == [survivor_rel], rels
        assert again.integrity_report().missing_in_trash == [], "السلة ما زالت تشير إلى ملف ذهب"

        # والباقي يُستعاد فعلًا: الرسالة لم تعد تدّعي عن السلة ما ليس فيها.
        restored = again.restore_from_trash(again.trashed_entries()[0])
        assert Path(restored.path).exists()
    finally:
        again.close()


def test_a_file_still_there_says_it_was_not_deleted(tmp_path: Path) -> None:
    library, trashed = library_with_two_trashed(tmp_path)
    victim = trashed[0]
    # الانقطاع قبل حذف الملف: السجلّ كُتب والملف ما زال في السلة.
    library.log_destructive(victim)
    library.close()

    again = Library(root=tmp_path / "lib", scan_now=False)
    try:
        said = " ".join(again.notices)
        assert "لم يكتمل الحذف النهائي" in said, said
        assert "ما زال في السلة بملفه" in said, said
        assert "أُزيل صفّها" not in said, said

        rels = [entry.rel_path for entry in again.trashed_entries()]
        assert victim.rel_path in rels, "أُزيل صفّ صورتها ما زالت في السلة"
        assert len(rels) == 2
    finally:
        again.close()
