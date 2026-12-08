"""قاعدة: فهرس تالف لا يمنع التطبيق من الفتح، ولا يُمحى بلا أثر.

قيست العلّة قبل الإصلاح: كتابة بايتات ليست قاعدة بيانات على library.db تجعل
``Library(...)`` يرفع ``sqlite3.DatabaseError: file is not a database``،
و``_open_library`` في main يعيد رفع الخطأ حين تكون المكتبة في مجلد البرنامج -
أي في الحالة العادية - فالتطبيق لا يفتح أصلاً ولا يقول شيئاً. والفهرس هو ما
يحمل ما ليس في الصور: التواريخ المعدّلة، والقص، والتصنيفات، وربط التكرارات،
وقائمة السلة.

الآن: يُنقل الملف التالف كما هو إلى اسم يحمل وقته، ويُبنى فهرس جديد، وتُقرأ
الصور من القرص، ويقول شريط التحذيرات ما جرى وأين صار الملف وما الذي لم يعد
معروضاً. والخطأ العارض (فهرس مقفول، أو قرص ممتلئ) لا يُنقل ملفه: نقل فهرس
سليم بسبب «database is locked» يمحو تعديلات المستخدم بلا سبب.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def make_image(path: Path, color=(30, 60, 90), size=(120, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_one_photo(tmp_path: Path) -> Path:
    make_image(tmp_path / "Data" / "d" / "2026-01-01_090000.jpg")
    library = Library(root=tmp_path, scan_now=True)
    assert library.count() == 1
    library.close()
    return tmp_path


def break_index(root: Path) -> bytes:
    garbage = b"not a database at all" * 100
    (root / "library.db").write_bytes(garbage)
    return garbage


def broken_files(root: Path) -> list[Path]:
    return sorted(root.glob("library-broken-*.db"))


def test_a_broken_index_is_set_aside_and_the_photos_come_back(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    garbage = break_index(root)

    library = Library(root=root, scan_now=True)
    try:
        # الصور تُقرأ من القرص كما هي، والفهرس الجديد يعمل
        assert library.count() == 1
        # التقرير حالة على المكتبة تُقرأ عند كل رسم، لا رسالة في طابور
        # يمحوها أول بناء لشريط التحذيرات.
        assert library.corrupt_index_notice
        assert "تالف" in library.corrupt_index_notice
        moved = broken_files(root)
        assert len(moved) == 1
        # الملف التالف محفوظ ببايتاته لا محذوف ولا مكتوب فوقه
        assert moved[0].read_bytes() == garbage
    finally:
        library.close()


def test_the_notice_says_where_the_old_index_is_and_what_it_held(
    tmp_path: Path,
) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    try:
        notice = library.corrupt_index_notice or ""
        assert "تالف" in notice
        assert broken_files(root)[0].name in notice
        assert "Trash" in notice
        assert "لم تُمسّ" in notice
        assert "التصنيفات" in notice
    finally:
        library.close()


def test_a_locked_index_is_not_moved_aside(tmp_path: Path, monkeypatch) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)

    def locked(self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Library, "_connect", locked)
    with pytest.raises(sqlite3.OperationalError):
        Library(root=root, scan_now=False)
    # لم يُنقل شيء: الفهرس السليم يبقى مكانه حين يكون الخطأ عارضاً
    assert broken_files(root) == []


def test_a_failed_open_registers_its_connection_so_it_gets_closed(
    tmp_path: Path, monkeypatch
) -> None:
    """ويندوز لا ينقل ملفاً يفتحه أحد، ولينكس ينقله: فيمرّ العطل هنا بلا أثر.

    قيس على ويندوز بعد إخفاق حقيقي: الاتصال يُفتح ثم يفشل PRAGMA على الملف
    التالف قبل أن يُسجَّل، فلا تُغلقه _drop_connections، فيبقى الملف مفتوحاً
    ويرفض ويندوز نقله، فيفشل الإصلاح نفسه. الحارس هنا لا يحاكي ويندوز: يفحص
    القاعدة التي يعتمد عليها النقل - كل اتصال أُنشئ لا بد أن تعرفه المكتبة
    حتى يُغلق قبل النقل.
    """
    root = library_with_one_photo(tmp_path)
    break_index(root)

    created: list[sqlite3.Connection] = []
    real_connect = sqlite3.connect
    me = threading.current_thread()

    def spy(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        # اتصالات هذا الاختبار تُفتح على هذا الخيط؛ غيرها من المكتبات لا يُحسب
        if threading.current_thread() is me:
            created.append(conn)
        return conn

    closed: list[sqlite3.Connection] = []
    real_drop = Library._drop_connections

    def drop(self) -> None:
        before = list(self._conns)
        real_drop(self)
        closed.extend(before)

    monkeypatch.setattr(sqlite3, "connect", spy)
    monkeypatch.setattr(Library, "_drop_connections", drop)

    library = Library(root=root, scan_now=False)
    try:
        assert created, "لم يُفتح أي اتصال"
        assert created[0] in closed, "الاتصال الذي فشل لم يُسجَّل فلم يُغلق"
        library.scan()
        assert library.count() == 1
    finally:
        library.close()


def test_the_new_index_is_writable(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    try:
        make_image(root / "Data" / "d" / "2026-02-02_090000.jpg", color=(90, 30, 30))
        library.scan()
        assert library.count() == 2
        entry = library.all_entries()[0]
        library.rotate_entry(entry, 1)
        assert entry.rotate == 1
    finally:
        library.close()


def test_the_library_screen_shows_the_notice(tmp_path: Path) -> None:
    root = library_with_one_photo(tmp_path)
    break_index(root)
    library = Library(root=root, scan_now=True)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        texts: list[str] = []
        stack = [instance.root.content]
        while stack:
            node = stack.pop()
            if isinstance(node, ft.Text) and isinstance(node.value, str):
                texts.append(node.value)
            for attr in ("content", "controls"):
                child = getattr(node, attr, None)
                if isinstance(child, list):
                    stack.extend(child)
                elif child is not None:
                    stack.append(child)
        said = " ".join(texts)
        assert "تالف" in said
        assert broken_files(root)[0].name in said
    finally:
        instance.thumbs.stop()
        library.close()
