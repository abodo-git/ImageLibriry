"""حراسة ما ينكسر على ويندوز وحده: المسارات داخل الملفات.

ثلاثة أعطال ظهرت على ويندوز ولم تظهر على لينكس، وكلها كانت افتراضاً في
الاختبار لا في البرنامج: صلاحية chmod، وقراءة ملف البطاقة مرة ثانية، والبحث
عن مسار خام داخل نص JSON. هذا الملف يحرس الصنف كله لا المثال: يثبت كيف يُكتب
مسار ويندوز داخل ملف الإعدادات، ويمنع الشكل الذي أنتج العطل من جديد.
"""

from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath

import core


def test_a_windows_path_survives_the_settings_file(tmp_path: Path) -> None:
    """مسار ويندوز يُكتب مهرَّباً في JSON: يُقرأ بعد التحليل، لا بالبحث في النص."""
    win = PureWindowsPath(r"C:\Users\abdalla\Pictures\ImageLibriry")
    saved = core.save_library_root(Path(str(win)), path=tmp_path / "settings.json")
    raw = saved.read_text(encoding="utf-8")

    # النسخة الخام لا تظهر في النص: كل شرطة مائلة مهرَّبة. من يبحث عنها هنا
    # ينجح على لينكس ويفشل على ويندوز، وهو العطل الذي حدث فعلاً.
    assert str(win) not in raw
    assert json.loads(raw)["library_root"] == str(win)
    assert core.load_library_root(tmp_path / "default", path=saved) == Path(str(win))


def _spelling(value: Path) -> str:
    """كتابة المسار بعد توحيد الفاصل وحالة الأحرف: للمقارنة لا للفتح."""
    return os.path.normcase(str(value).replace("\\", "/").rstrip("/"))


def same_file(left: object, right: object) -> bool:
    """هل المساران ملفٌّ واحد؟ الفاصل وحالة الأحرف لا يصنعان ملفاً آخر.

    البرنامج يضع src = str(path)، فيكتب ويندوز "\\" بينما الاختبار يكتب "/".
    مقارنة النصين تفشل هناك ولو كان الملف نفسه، فتُقارن المسارات كمسارات.
    """
    a, b = Path(str(left)), Path(str(right))
    if a == b:
        return True
    return _spelling(a) == _spelling(b)


def contains_file(sources: list[str], path: object) -> bool:
    """هل بين ما عرضه البرنامج مسارٌ لهذا الملف؟"""
    return any(same_file(source, path) for source in sources)


def posix_spelled_paths(directory: Path, skip: str = "") -> list[str]:
    """أسطر تقارن مساراً بكتابة POSIX وحدها، وهي تفشل على ويندوز وحدها."""
    offenders: list[str] = []
    for source in sorted(directory.glob("test_*.py")):
        if source.name == skip:
            continue
        for number, line in enumerate(
            source.read_text(encoding="utf-8").splitlines(), 1
        ):
            if ".as_posix()" in line:
                offenders.append(f"{source.name}:{number}")
    return offenders


def raw_text_path_searches(directory: Path, *, skip: str = "") -> list[str]:
    """يعيد مواضع البحث عن مسار داخل نص ملف: assert ... in ...read_text(...).

    البحث عن مسار خام في نص ملف يعمل على لينكس ويفشل على ويندوز لأن الشرطة
    المائلة تُكتب مهرَّبة، فيظهر العطل على جهاز المستخدم فقط.
    """
    offenders: list[str] = []
    for source in sorted(directory.glob("test_*.py")):
        if source.name == skip:
            # الحارس نفسه يذكر الأنماط التي يبحث عنها، فيُستثنى من الفحص.
            continue
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if "assert" in line and " in " in line and "read_text(" in line:
                offenders.append(f"{source.name}:{number}")
    return offenders


def test_no_test_searches_raw_file_text_for_a_path() -> None:
    """قاعدة: المسار يُقارن بعد تحليل الملف، لا بالبحث عنه في نصه."""
    assert raw_text_path_searches(Path(__file__).parent, skip=Path(__file__).name) == []


def test_the_guard_itself_catches_the_pattern(tmp_path: Path) -> None:
    """الحارس يمسك الشكل فعلاً: حارس لا يفشل أبداً ليس حارساً."""
    bad = tmp_path / "test_bad.py"
    bad.write_text(
        'assert str(root / "other") in settings.read_text(encoding="utf-8")\n',
        encoding="utf-8",
    )
    good = tmp_path / "test_good.py"
    good.write_text(
        'assert json.loads(settings.read_text(encoding="utf-8"))["root"] == str(root)\n',
        encoding="utf-8",
    )
    assert raw_text_path_searches(tmp_path) == ["test_bad.py:1"]


def test_the_same_file_spelled_two_ways_compares_equal() -> None:
    """نفس الملف بفاصلين مختلفين: يُقارن مساواةً، لا نصاً."""
    assert same_file(r"C:\Users\abdalla\Pictures\a.jpg", "C:/Users/abdalla/Pictures/a.jpg")
    assert not same_file("C:/Users/abdalla/Pictures/a.jpg", "C:/Users/abdalla/Pictures/b.jpg")


def test_no_test_spells_a_path_the_posix_way() -> None:
    """قاعدة: مسار البرنامج يُقارن بمساعد واحد، لا بكتابة POSIX."""
    assert posix_spelled_paths(Path(__file__).parent, skip=Path(__file__).name) == []


def test_the_guard_catches_the_posix_spelling(tmp_path: Path) -> None:
    """الحارس يمسك الشكل فعلاً: حارس لا يفشل أبداً ليس حارساً."""
    bad = tmp_path / "test_bad.py"
    bad.write_text("assert expected.as_posix() in images\n", encoding="utf-8")
    good = tmp_path / "test_good.py"
    good.write_text("assert contains_file(images, expected)\n", encoding="utf-8")
    assert posix_spelled_paths(tmp_path) == ["test_bad.py:1"]


def unnormalised_path_strings(directory: Path, *, skip: str = "") -> list[str]:
    """أسطر تبني نصّ مسار من ``relative_to`` بلا توحيد الفاصل.

    الشكل الذي أنتج عطلين في ليلتين: ``str(path.relative_to(root))`` يعطي «\\»
    على ويندوز، ويُقارن بنصّ فيه «/» فيسقط الاختبار هناك وحده (run 49690621207،
    run 49687070745). القاعدة: من بنى نصّاً من مسار وحّد الفاصل في السطر نفسه
    (``.replace(os.sep, "/")`` أو ``.replace("\\\\", "/")``).
    """
    offenders: list[str] = []
    for source in sorted(directory.glob("test_*.py")):
        if source.name == skip:
            continue
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if "relative_to(" not in line or "str(" not in line:
                continue
            if "replace(" in line:
                continue
            offenders.append(f"{source.name}:{number}")
    return offenders


def test_no_test_builds_a_path_string_without_normalising() -> None:
    assert unnormalised_path_strings(Path(__file__).parent, skip=Path(__file__).name) == []


def test_the_guard_catches_an_unnormalised_path_string(tmp_path: Path) -> None:
    bad = tmp_path / "test_bad.py"
    bad.write_text(
        'names = [str(path.relative_to(root)) for path in root.rglob("*")]\n',
        encoding="utf-8",
    )
    good = tmp_path / "test_good.py"
    good.write_text(
        'names = [str(p.relative_to(root)).replace(os.sep, "/") for p in root.rglob("*")]\n',
        encoding="utf-8",
    )
    assert unnormalised_path_strings(tmp_path) == ["test_bad.py:1"]
