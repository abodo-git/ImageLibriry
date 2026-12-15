"""قاعدة: الفشل لا يمحو ما وقع قبله.

قيس قبل الإصلاح: استيراد مجلد انقطع بعد أن وصلت صورتان كان يُغلق الحوار، ولا
يحدّث الشاشة، ويقول سبب الفشل وحده. فمن استورد خمسين صورة فوصلت عشرون ثم
انقطع، قرأ «تعذّر الاستيراد» وشاشة قديمة، ولم يعرف أن عشرين صورة في مكتبته —
والقاعدة التي تحكم الإيقاف (قل الرقم) لا تحكم الفشل.

والمقيس هنا شيئان: أن الجملة تقول العدد، وأن العدد صحيح على القرص.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from test_ui_flows import FakePage, make_image

import main as app_module
from core import Library


def library_at(tmp_path: Path) -> Library:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    return Library(root=root)


def source_folder(tmp_path: Path, count: int = 4) -> Path:
    source = tmp_path / "src" / "رحلة"
    for index in range(count):
        make_image(source / f"{index}.jpg", (index * 30, 40, 50))
    return source


def said_texts(page: FakePage) -> list[str]:
    return [item.content.value for item in page.dialogs if isinstance(item, ft.SnackBar)]


def test_a_crash_after_two_photos_says_they_are_in_the_library(tmp_path: Path) -> None:
    library = library_at(tmp_path)
    source = source_folder(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)

    real_pairs = library._import_pairs
    copied: list[int] = []

    def pairs_then_crash(pairs, base, report, *, progress=None, should_stop=None):
        real_pairs(pairs[:2], base, report, progress=progress, should_stop=should_stop)
        copied.append(report.added)
        raise RuntimeError("the disk went away")

    library._import_pairs = pairs_then_crash  # type: ignore[method-assign]
    shown: list[int] = []
    instance.show_library = lambda *a, **k: shown.append(1)  # type: ignore[method-assign]
    try:
        instance._start_import(source)
        # الحقنة وقعت: صورتان نُسختا ثم انقطع العمل، وإلا فالاختبار يقيس لا شيء.
        assert copied == [2], copied
        assert library.count("ok") == 2, "ما وصل إلى القرص ليس صورتين"

        texts = said_texts(page)
        assert texts, "لم تُعرض أي رسالة عن الفشل"
        said = texts[-1]
        assert "قبل التوقّف" in said, said
        assert "صورتان" in said, said
        assert shown == [1], "لم تُحدَّث الشاشة لترى الصور التي وصلت"
    finally:
        instance.thumbs.stop()
        library.close()


def test_a_refused_folder_claims_no_additions(tmp_path: Path) -> None:
    """الرفض قبل أي عمل لا يدّعي إضافة: لا «أُضيفت» حين لم يُضف شيء."""
    library = library_at(tmp_path)
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    shown: list[int] = []
    instance.show_library = lambda *a, **k: shown.append(1)  # type: ignore[method-assign]
    try:
        instance._start_import(library.data_dir)
        said = said_texts(page)[-1]
        assert "مكتبتك بالفعل" in said, said
        assert "قبل التوقّف" not in said, said
        assert shown == [], "شاشة تُحدَّث بلا شيء يُرى"
    finally:
        instance.thumbs.stop()
        library.close()
