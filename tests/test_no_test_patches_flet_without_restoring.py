"""قاعدة: اختبار لا يضبط `ft` ضبطاً لا يُعاد، فلا يُصلح اختباراً بعده.

قيس (06:25): `tests/test_failure_names.py` وحده = 3 سقطت / 1 نجح، ونفسه داخل
الحزمة الكاملة ينجح. السبب سبعة أسطر في `test_crop_frame.py` وسطر في
`test_dates.py` تضبط ``ft.BaseControl.update = lambda self: None`` بلا إعادة،
فيبقى الضبط في العملية كلها ويصمت خطأ «Control must be added to the page
first» في كل اختبار يعمل بعده. أي أن الحزمة الخضراء كانت تعتمد على ترتيب
التجميع، وأن ثلاثة اختبارات لم تكن تقيس ما تدّعيه.

والحارس يقرأ كل ملفات `tests/` بـ``ast``، ويسقط على أي إسناد لعنصر من عناصر
Flet خارج ``monkeypatch.setattr``. والضبط عبر ``monkeypatch`` مسموح لأنه
يُعاد وحده بعد الاختبار.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
FLET_NAMES = {"ft", "flet"}


def is_flet_attribute(node: ast.AST) -> bool:
    """هل هذا التعبير عنصر من عناصر Flet، مثل ``ft.BaseControl.update``؟"""
    while isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id in FLET_NAMES:
            return True
        node = node.value
    return False


def unrestored_patches(tree: ast.AST) -> list[int]:
    """أرقام الأسطر التي تضبط Flet بلا ``monkeypatch`` في هذا الملف."""
    lines: list[int] = []
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "setattr"
            and node.args
        ):
            targets = [node.args[0]]
        for target in targets:
            if isinstance(target, ast.Attribute) and is_flet_attribute(target):
                lines.append(node.lineno)
    return lines


def test_the_guard_catches_a_bare_patch() -> None:
    """الضابط: حارس لا يسقط على السطر الذي جاء يمنعه لا يحرس شيئاً."""
    planted = ast.parse("ft.BaseControl.update = lambda self: None\n")
    assert unrestored_patches(planted) == [1]
    planted = ast.parse("setattr(ft.BaseControl, 'update', lambda self: None)\n")
    assert unrestored_patches(planted) == [1]


def test_the_guard_allows_a_patch_that_is_restored() -> None:
    allowed = ast.parse("monkeypatch.setattr(ft.BaseControl, 'update', lambda _self: None)\n")
    assert unrestored_patches(allowed) == []
    plain = ast.parse("value = ft.Text('x')\n")
    assert unrestored_patches(plain) == []


def test_no_test_file_patches_flet_without_restoring_it() -> None:
    files = sorted(TESTS.glob("*.py"))
    # النطاق نفسه مقيس: حارس يقرأ نصف الشجرة يحرس نصفها.
    assert len(files) > 40, len(files)
    assert TESTS / "test_crop_frame.py" in files
    offenders: list[str] = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line in unrestored_patches(tree):
            offenders.append(f"{path.name}:{line}")
    assert not offenders, "ضبط Flet بلا إعادة: " + "، ".join(offenders)
