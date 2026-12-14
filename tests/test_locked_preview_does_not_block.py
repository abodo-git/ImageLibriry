"""معاينة لا تُحذف لا تُسقط العمل: لا النقل، ولا الإزالة، ولا الحذف النهائي.

كانت ``_delete_previews`` حلقة بلا حارس تُنادى من ستة مواضع، فملف معاينة مفتوح
في نافذة عرض (ويندوز يرفض حذفه) كان كافياً لرفض نقل التصنيف، ولترك الإزالة
نصفها. وأسوأها ``purge``: الملف يُحذف فعلاً، ثم يُرفع الخطأ قبل
``log_destructive``، فيضيع سجلّ ما ذهب ولا تُفرَّغ بقية السلة - أي أن المستخدم
لا يعرف أن صوراً ذهبت.

والمعاينة تُبنى من الأصل عند الطلب، فتعذّر حذفها ليس فشلاً في الصورة: يُقال
عدده، ويمضي العمل.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core import Library


def make_library(root: Path, count: int = 2) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (200, 150), (30 + index * 40, 90, 160)).save(
            folder / f"2026-01-0{index + 1}_030405.jpg"
        )
    library = Library(root=root)
    library.scan()
    return library


def preview_of(library: Library, rel_path: str) -> Path:
    entry = library.entries[rel_path]
    return library.preview_path(entry)


def block_unlink(monkeypatch, victim: Path) -> list[str]:
    """حذف واحد يفشل عند حدّ النظام، والباقي يمرّ."""
    real = Path.unlink
    blocked: list[str] = []

    def unlink_or_fail(self: Path, missing_ok: bool = False) -> None:
        if self == victim:
            blocked.append(str(self))
            raise PermissionError(13, "Permission denied")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink_or_fail)
    return blocked


def test_a_preview_that_cannot_be_deleted_does_not_stop_the_purge(
    tmp_path: Path, monkeypatch
) -> None:
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        victim = preview_of(library, rel_path)
        assert victim.exists()
        entry = library.entries[rel_path]
        library.trash(entry)

        blocked = block_unlink(monkeypatch, victim)
        library.purge(library.trashed_entries()[0])
        monkeypatch.undo()

        assert blocked == [str(victim)], "لم تقع الحقنة، فالاختبار لا يقيس شيئاً"
        # الصورة ذهبت فعلاً، وسجلّ الحذف كُتب: هذا ما كان يضيع
        assert not entry.path.exists()
        assert library.unseen_destructive(), "ضاع سجلّ حذف نهائي وقع"
        assert library.row(rel_path) is None
        # ويُقال عدد المعاينات العالقة، ولا يُقال إن الحذف فشل
        said = " ".join(library.notices)
        assert "Thumbnails" in said
        assert "الصورة نفسها حُذفت" in said
    finally:
        library.close()


def test_the_count_is_of_what_was_not_deleted(tmp_path: Path, monkeypatch) -> None:
    """العدد عمّا تعذّر فعلاً، لا عمّا كان مرشّحاً للحذف."""
    library = make_library(tmp_path)
    try:
        rel_path = library.all_entries()[0].rel_path
        entry = library.entries[rel_path]
        victim = preview_of(library, rel_path)
        assert victim.exists()
        blocked = block_unlink(monkeypatch, victim)
        failed = library._delete_previews(entry)
        monkeypatch.undo()
        assert blocked
        assert failed == 1
        assert victim.exists(), "العائد 1 وملف لم يبقَ: العدد لا يصف ما جرى"
    finally:
        library.close()


def test_removing_and_forgetting_do_not_raise_on_a_locked_preview(
    tmp_path: Path, monkeypatch
) -> None:
    """المسارَان يقيسهما الاختبار وحده، ونصّهما وعد ألّا يُسقطا الإزالة."""
    library = make_library(tmp_path, count=2)
    try:
        first = library.all_entries()[0]
        victim = preview_of(library, first.rel_path)
        block_unlink(monkeypatch, victim)
        library.remove(first, delete_file=False)
        second = library.all_entries()[-1]
        victim2 = preview_of(library, second.rel_path)
        block_unlink(monkeypatch, victim2)
        library.forget(second)
        monkeypatch.undo()
        assert library.row(first.rel_path)["status"] == "hidden"
        assert library.row(second.rel_path) is None
    finally:
        library.close()


def test_a_locked_preview_does_not_refuse_a_category_move(
    tmp_path: Path, monkeypatch
) -> None:
    """النقل كان يُرفض لأن ملفاً مشتقاً لم يُحذف، والصورة سليمة."""
    library = make_library(tmp_path, count=1)
    try:
        entry = library.all_entries()[0]
        victim = preview_of(library, entry.rel_path)
        blocked = block_unlink(monkeypatch, victim)
        moved = library.move_to_category(entry, "سفر")
        monkeypatch.undo()
        assert blocked
        assert moved.rel_path.startswith("سفر/")
        assert moved.path.exists()
        assert library.row(moved.rel_path) is not None
    finally:
        library.close()
