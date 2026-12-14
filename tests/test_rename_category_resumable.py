"""إعادة تسمية التصنيف: انقطاعها في المنتصف لا يترك حالة لا تُفسَّر، والإعادة تكمل.

كان النقل يبني قائمة ثم يُنفّذها كلها في معاملة واحدة، ولو فشل شيء تراجع عن
كل شيء بأفضل جهد. والتراجع نفسه قد يفشل، فيبقى مجلد بالاسم الجديد وصفوف
بالاسم القديم. الآن كل صورة تُقرَّر من القرص والفهرس معاً في كل مرة، فالإعادة
تُكمل الباقي ولا تنقل صورة مرتين.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library, UserFacingValueError


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def make_library(tmp_path: Path, names: tuple[str, ...] = ("one", "two")) -> Library:
    for index, name in enumerate(names):
        make_image(
            tmp_path / "Data" / "a" / f"2026-01-{index + 1:02d}_030405-{name}.jpg",
            color=(index * 60 % 255, 20, 30),
        )
    library = Library(root=tmp_path)
    library.scan()
    for entry in library.all_entries():
        library.ensure_thumbnail(entry)
    return library


def rows_by_rel(library: Library) -> dict[str, dict]:
    return {
        row["rel_path"]: dict(row)
        for row in library.conn.execute(
            "SELECT rel_path, folder, thumb, card, fit FROM items"
        )
    }


def test_a_failure_mid_rename_names_the_photo_and_says_the_retry_finishes(
    tmp_path: Path, monkeypatch
) -> None:
    library = make_library(tmp_path)
    before = rows_by_rel(library)
    victim = sorted(before)[1]
    real = library._carry_derived
    hits = {"count": 0}

    def flaky(old_rel, new_rel, card, fit):
        if old_rel == victim:
            hits["count"] += 1
            raise OSError(13, "Permission denied", str(old_rel))
        return real(old_rel, new_rel, card, fit)

    monkeypatch.setattr(library, "_carry_derived", flaky)
    with pytest.raises(UserFacingValueError) as caught:
        library.rename_category("a", "b")

    assert hits["count"] == 1, hits
    said = str(caught.value)
    assert "أعد المحاولة لتكمل الباقي" in said, said
    assert Path(victim).name in said, said

    # ما نجح انتقل صفّه، وما فشل بقي صفّه على القديم - وهذا ما تقرأه الإعادة.
    after = rows_by_rel(library)
    moved = [rel for rel in after if rel.startswith("b/")]
    assert len(moved) == 1, after
    assert victim in after, "صفّ الصورة الفاشلة تغيّر رغم الفشل"
    assert (library.data_dir / "b").is_dir()
    assert not (library.data_dir / "a").exists()

    # الإعادة: تُكمل الباقي بلا نقل ثانٍ لما انتقل.
    monkeypatch.setattr(library, "_carry_derived", real)
    moved_now = library.rename_category("a", "b")
    assert moved_now == 1, moved_now
    final = rows_by_rel(library)
    assert all(rel.startswith("b/") for rel in final), final
    for rel in final:
        assert (library.data_dir / rel).exists(), rel
        assert final[rel]["thumb"], f"مصغرة ضاعت في {rel}"
        assert (library.root / final[rel]["thumb"]).exists(), rel
    assert library.count("ok") == 2
    library.close()


def test_two_folders_with_the_two_names_are_not_merged(
    tmp_path: Path, monkeypatch
) -> None:
    """مجلدان بالاسمين: يُرفض الدمج بلا قرار، ولا يُمحى ملف من أيّهما."""
    library = make_library(tmp_path, names=("one",))
    victim = sorted(rows_by_rel(library))[0]
    real = library._carry_derived

    def flaky(old_rel, new_rel, card, fit):
        raise OSError(13, "Permission denied", str(old_rel))

    monkeypatch.setattr(library, "_carry_derived", flaky)
    with pytest.raises(UserFacingValueError):
        library.rename_category("a", "b")
    monkeypatch.setattr(library, "_carry_derived", real)

    # الصورة الآن في المسار الجديد وصفّها في القديم، ومجلد بالاسم القديم عاد.
    new_rel = "b/" + victim[len("a/") :]
    copy_at_old = library.data_dir / victim
    copy_at_old.parent.mkdir(parents=True, exist_ok=True)
    copy_at_old.write_bytes((library.data_dir / new_rel).read_bytes())

    with pytest.raises(UserFacingValueError) as caught:
        library.rename_category("a", "b")
    assert "فلا يُدمجان بلا قرار منك" in str(caught.value), str(caught.value)
    # ولم يُمحَ أي من الملفين ولم يُنقل شيء.
    assert copy_at_old.exists()
    assert (library.data_dir / new_rel).exists()
    library.close()


def test_a_finished_repair_says_it_was_a_repair(tmp_path: Path, monkeypatch) -> None:
    """إعادة تسمية أكملت محاولة انقطعت تُقال: الإصلاح لا يبدو كنجاح أول مرة."""
    import flet as ft
    from test_ui_flows import FakePage

    import main as app_module

    library = make_library(tmp_path, names=("one",))
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    real = library._carry_derived

    def flaky(old_rel, new_rel, card, fit):
        raise OSError(13, "Permission denied", str(old_rel))

    monkeypatch.setattr(library, "_carry_derived", flaky)
    try:
        with pytest.raises(UserFacingValueError):
            library.rename_category("a", "b")
        monkeypatch.setattr(library, "_carry_derived", real)

        instance._rename_category_dialog("a")
        dialog = page.dialogs[-1]
        field = dialog.content.controls[0]
        field.value = "b"
        # زر الحفظ هو الثاني في الحوار (الأول إلغاء)
        save = dialog.actions[1]
        save.on_click(None)

        texts = [
            item.content.value
            for item in page.dialogs
            if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
        ]
        assert any("استُكملت إعادة تسمية كانت قد انقطعت" in text for text in texts), texts
        assert all(rel.startswith("b/") for rel in rows_by_rel(library))
    finally:
        instance.thumbs.stop()
        library.close()


def test_renaming_a_category_with_no_photos_does_not_say_zero(tmp_path: Path) -> None:
    """تصنيف بلا صور: تُقال حالته، لا «وانتقلت معه لا صور»."""
    import flet as ft
    from test_ui_flows import FakePage

    import main as app_module

    (tmp_path / "Data" / "فارغ").mkdir(parents=True)
    library = Library(root=tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    instance.thumbs.stop()
    try:
        instance._rename_category_dialog("فارغ")
        dialog = page.dialogs[-1]
        dialog.content.controls[0].value = "ممتلئ"
        dialog.actions[1].on_click(None)
        texts = [
            item.content.value
            for item in page.dialogs
            if isinstance(item, ft.SnackBar) and isinstance(item.content, ft.Text)
        ]
        assert any("ولا صور فيه" in text for text in texts), texts
        assert not any("لا صور" in text and "وانتقلت" in text for text in texts), texts
        assert (library.data_dir / "ممتلئ").is_dir()
    finally:
        instance.thumbs.stop()
        library.close()
