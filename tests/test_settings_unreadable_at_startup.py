"""قاعدة: إعداد لا يُقرأ عند الإقلاع يُقال سببه، لأنه يعرض مكتبة غير المكتبة.

``load_library_root`` كان يعود إلى الافتراضي صامتاً على أي خطأ: ملف إعدادات
تالف يعني أن مجلد المكتبة المحفوظ لم يُقرأ، وأن ما يُعرض على الشاشة مكتبة
مجلد البرنامج — مكتبة أخرى، بلا صورة واحدة من صور صاحبها. والعودة الصامتة
تقرأ كأول تشغيل.

والفرق الذي يقيسه هذا الملف: «لا ملف إعداد بعد» ليس عطلاً ولا كلام له؛ و«ملف
لا يُقرأ» عطل يُقال.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image
from test_back_to_your_place import FakePage

import main as app_module
from core import Library, load_library_root


def test_no_settings_file_is_the_default_without_a_word(tmp_path: Path) -> None:
    problems: list[str] = []
    root = load_library_root(
        tmp_path / "default", path=tmp_path / "missing.json", problems=problems
    )
    assert root == tmp_path / "default"
    assert problems == [], problems


def test_a_corrupt_settings_file_says_so_and_names_the_file(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    settings.write_text("{ هذا ليس JSON", encoding="utf-8")
    problems: list[str] = []

    root = load_library_root(tmp_path / "default", path=settings, problems=problems)

    assert root == tmp_path / "default"
    assert len(problems) == 1, problems
    assert settings.name in problems[0], problems[0]
    assert "غير صالح" in problems[0], problems[0]
    assert "مكتبة مجلد البرنامج" in problems[0], problems[0]


def test_a_settings_file_without_a_path_says_so(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    settings.write_text('{"library_root": 17}', encoding="utf-8")
    problems: list[str] = []

    load_library_root(tmp_path / "default", path=settings, problems=problems)

    assert len(problems) == 1, problems
    assert "مسار مكتبة صالحاً" in problems[0], problems[0]


def test_a_valid_settings_file_is_read_without_a_word(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    settings.write_text('{"library_root": "/photos/lib"}', encoding="utf-8")
    problems: list[str] = []

    root = load_library_root(tmp_path / "default", path=settings, problems=problems)

    assert root == Path("/photos/lib")
    assert problems == [], problems


def test_the_message_reaches_the_screen_not_a_log(tmp_path: Path) -> None:
    """يقول ما فعله في مكان يقرأه صاحبه بعد الإقلاع: شعار، لا سطر في سجل."""
    path = tmp_path / "lib" / "Data" / "a" / "p.jpg"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (40, 30), (10, 20, 30)).save(path)
    library = Library(root=tmp_path / "lib", scan_now=True)
    page = FakePage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        message = (
            "ملف الإعدادات settings.json غير صالح، فلم يُقرأ مجلد مكتبتك،"
            " وتُعرض الآن مكتبة مجلد البرنامج. اختر مجلدك من الإعدادات."
        )
        library.notices.append(message)

        app.show_library()

        shown = [
            node.value
            for node in _walk(app.root)
            if isinstance(node, ft.Text) and isinstance(node.value, str)
        ]
        assert any(message in text for text in shown), "الرسالة لم تصل إلى الشاشة"
    finally:
        app.thumbs.stop()
        library.close()


def _walk(control) -> list:
    found, stack = [], [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attribute in ("content", "controls", "actions"):
            child = getattr(node, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found

def test_the_app_says_why_it_opened_another_library(
    tmp_path: Path, monkeypatch
) -> None:
    """المسار كاملاً: إعداد تالف → مكتبة مجلد البرنامج → سطر على الشاشة.

    وهذا ما يقيس الوصلة لا العرض: حذف نقل السبب إلى إشعارات المكتبة في
    ``_open_library`` يُسقطه.
    """
    config = tmp_path / "config"
    settings = config / "ImageLibriry" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{ تالف", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("APPDATA", str(config))
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    monkeypatch.setattr(app_module, "BASE_DIR", app_dir)
    page = FakePage()

    instance = app_module.ImageLibraryApp(page, auto_scan=False)
    try:
        assert instance.library.root == app_dir, instance.library.root
        shown = [event.text for event in instance._event_notices]
        assert any("غير صالح" in text for text in shown), shown
        assert any("settings.json" in text for text in shown), shown
    finally:
        instance.thumbs.stop()
        instance.library.close()
