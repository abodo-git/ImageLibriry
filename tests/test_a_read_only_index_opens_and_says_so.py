"""فهرس لا يُكتب عليه: المكتبة تُفتح وتُعرض، وتُقال الحال والمخرج.

قيس (00:51): ملف فهرس للقراءة فقط (صلاحية تغيّرت، أو مشاركة صارت للقراءة فقط)
كان يجعل `Library(...)` يرفع `sqlite3.OperationalError: attempt to write a
readonly database`، و`_open_library` يعيد رفعه حين تكون المكتبة في مجلد
البرنامج — أي في الحالة العادية. فالتطبيق لا يفتح، والرسالة إنجليزية على نسخة
بلا نافذة أوامر: الحال الوحيد الذي لا يقول فيه البرنامج شيئاً.

الآن: تُفتح المكتبة للعرض (`read_only`)، ويُقال في جملة واحدة ما الخطأ وما
معناه، ويُمنع كل فعل كاتب بجملة عربية قبل أن يحاول — لا واحداً واحداً برسالة
SQLite. والمخرج: فهرس جديد فوق الصور نفسها، أو نسخ المكتبة إلى مجلد يُكتب فيه.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library, UserFacingError


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def readonly_library(tmp_path: Path) -> Path:
    root = tmp_path / "lib"
    folder = root / "Data" / "d"
    folder.mkdir(parents=True)
    for index in range(3):
        Image.new("RGB", (60, 40), (10 + index * 40, 20, 30)).save(
            folder / f"a{index}.jpg"
        )
    library = Library(root=root, scan_now=True)
    library.close()
    for path in root.glob("library.db*"):
        os.chmod(path, 0o444)
    return root


def unlock(root: Path) -> None:
    for path in root.glob("library.db*"):
        # ويندوز لا يمنع الكتابة بهذه الطريقة، فلا شيء يُعاد.
        with contextlib.suppress(OSError):
            os.chmod(path, 0o644)


def test_the_library_opens_and_reads(tmp_path: Path) -> None:
    root = readonly_library(tmp_path)
    library = Library(root=root, scan_now=False)
    try:
        assert library.read_only is True
        assert len(library.all_entries()) == 3
        assert library.search("a1"), "القراءة تبقى"
        notice = " ".join(library.notices)
        assert "لا يمكن الكتابة عليه" in notice, notice
        assert "للعرض لا للتغيير" in notice, notice
        assert "فهرس جديد" in notice, notice
    finally:
        library.close()
        unlock(root)


def test_every_write_is_refused_with_one_arabic_sentence(tmp_path: Path) -> None:
    root = readonly_library(tmp_path)
    library = Library(root=root, scan_now=False)
    try:
        entry = library.all_entries()[0]
        for action, call in (
            ("إعادة التسمية", lambda: library.rename(entry, "اسم")),
            ("السلة", lambda: library.trash(entry)),
            ("التاريخ", lambda: library.set_date(entry, entry.date)),
            ("الفحص", library.scan),
        ):
            with pytest.raises(UserFacingError) as raised:
                call()
            said = str(raised.value)
            assert "المكتبة مفتوحة للعرض فقط" in said, f"{action}: {said}"
            assert "readonly" not in said.lower(), f"{action}: نصّ نظام: {said}"
    finally:
        library.close()
        unlock(root)


def test_the_way_out_builds_a_new_index_over_the_same_photos(tmp_path: Path) -> None:
    root = readonly_library(tmp_path)
    library = Library(root=root, scan_now=False)
    try:
        assert library.read_only is True
        unlock(root)
        built = library.rebuild_index_here()
        assert built == 3, built
        assert library.read_only is False
        entry = library.all_entries()[0]
        library.rename(entry, "اسم")
        assert entry.name == "اسم"
        # الفهرس القديم نُقل ولم يُحذف.
        assert list(root.glob("library-readonly-*.db")), sorted(
            path.name for path in root.iterdir()
        )
    finally:
        library.close()
        unlock(root)


def controls_of(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls", "actions"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and not isinstance(child, str):
                stack.append(child)
    return found


def test_the_strip_says_it_with_a_button_to_the_way_out(tmp_path: Path) -> None:
    root = readonly_library(tmp_path)
    library = Library(root=root, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        instance._rebuild_alerts()
        nodes = [
            node
            for alert in instance._alerts_area.controls
            for node in controls_of(alert)
        ]
        said = " ".join(
            node.value for node in nodes if isinstance(node, ft.Text) and node.value
        )
        assert "لا يمكن الكتابة عليه" in said, said
        labels = [
            node.content
            for node in nodes
            if isinstance(node, ft.TextButton) and isinstance(node.content, str)
        ]
        assert "ابنِ فهرساً جديداً" in labels, labels
    finally:
        library.close()
        unlock(root)


def test_every_writer_refuses_before_it_writes() -> None:
    """كل دالة تكتب في الفهرس تمنع نفسها في وضع القراءة فقط.

    القاعدة من Main: تُمنع الأفعال لا تُترك تفشل واحدة واحدة. والفحص يعدّ
    الدوال التي تكتب في `items` من الشيفرة، ويطلب في كل واحدة
    `_refuse_when_read_only` أو إعفاءً مكتوباً.
    """
    import ast

    source = (Path(__file__).resolve().parent.parent / "core.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    library_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "Library"
    )
    exempt = {
        # كاتبان داخليان يُناديان من أبواب ممنوعة أصلاً، ومنعُهما هنا يمنع
        # الإقلاع نفسه (الاستئناف والترحيل يعملان قبل أن يُعرف الوضع).
        "_insert_entry",
        "_touch",
        "_write_moved_row",
        "_finish_interrupted_trash",
        "_report_interrupted_purge",
        "_migrate_trashed_keys",
        "_migrate_legacy",
        "_set_aside_broken_index",
        "_open_read_only",
        "_prepare",
        "_save_groups",
        "_ensure_columns",
        "_fill_colour_from",
        "_record_thumb_stamp",
        "_forget_the_old_file",
        "_put_back",
        "_carry_failure_records",
        "_carry_derived",
        "_drop_thumbs",
        "_drop_card",
        "_drop_fit",
        "_delete_previews",
        "_write_card",
        "_write_fit_view",
        "_set_meta",
        "_mark_backfill_done",
        "_backfill_once",
        "_scan",
        "_renamed_paths",
        "rebuild_index_here",
        "_open",
        # يبني فهرس البحث حين لا يكون جاهزاً: لا يكتب في `items`، وفي وضع
        # القراءة فقط يبقى العلم غير جاهز فلا يُبنى شيء (يفشل بهدوء ويُقرأ
        # من مسار البحث الاحتياطي).
        "ensure_search_index",
        # ينسخ المكتبة إلى مجلد آخر، ويكتب في **النسخة** لا في المكتبة
        # المفتوحة: تصفير المؤشرات المشتقة (القرار 94) يقع في قاعدة النسخة
        # بعد نسخها بـbackup. ومنعُه هنا يمنع الطريق الثاني للخروج من وضع
        # القراءة فقط - وهو الطريق الذي وُجد من أجله.
        "copy_to",
    }
    offenders: list[str] = []
    for node in library_class.body:
        if not isinstance(node, ast.FunctionDef) or node.name in exempt:
            continue
        writes = any(
            isinstance(inner, ast.Constant)
            and isinstance(inner.value, str)
            and ("INSERT INTO items" in inner.value or "UPDATE items" in inner.value
                 or "DELETE FROM items" in inner.value)
            for inner in ast.walk(node)
        )
        if not writes:
            continue
        calls = {
            inner.attr
            for inner in ast.walk(node)
            if isinstance(inner, ast.Attribute)
        }
        if "_refuse_when_read_only" not in calls:
            offenders.append(node.name)
    assert not offenders, "دوال تكتب ولا تمنع نفسها في وضع القراءة فقط: " + "، ".join(
        sorted(offenders)
    )


def test_the_state_is_said_once_on_screen(tmp_path: Path) -> None:
    """الجملة تُقال مرة واحدة: الشريط الثابت، لا بطاقة حدث تحته بالجملة نفسها.

    قيس (01:31، نافذة 920) في صورة: الشريط الأحمر يقول الحالة ومعه الزرّان،
    وتحته مباشرة بطاقة حدث تقول الجملة نفسها بلا زرّ. الحالة واحدة، فتُقال مرة.
    """
    root = readonly_library(tmp_path)
    library = Library(root=root, scan_now=False)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        instance.thumbs.stop()
        instance._rebuild_alerts()
        said = [
            node.value
            for alert in instance._alerts_area.controls
            for node in controls_of(alert)
            if isinstance(node, ft.Text)
            and node.value
            and "لا يمكن الكتابة عليه" in node.value
        ]
        assert len(said) == 1, said
    finally:
        library.close()
        unlock(root)
