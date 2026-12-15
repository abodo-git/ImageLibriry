"""قاعدة: طريقة عامة في ``Library`` لا يناديها البرنامج طريقة ميتة — تُعدّ.

قيس (15:44): من 114 طريقة عامة في ``Library``، تسع لا يناديها أي ملف في
البرنامج (لا `ui/` ولا `core.py` ولا `main.py` ولا `selftest.py`)، ويُمارسها
اختبار وحده — إلا ``in_category`` فلا اختبار لها أيضاً: ``load``،
``missing_entries``، ``hidden_entries``، ``in_category``، ``entries_in``،
``without_duplicates``، ``forget``، ``count_thumb_failures``،
``count_missing_thumbs``. وهي من صنف الثابت غير المقروء (قرار 47) والدالة
الخاصة غير المنادىة (قرار 48)، لكن على السطح العام: القارئ يظن أن للصور
المخفية باباً في البرنامج، وليس لها باب، ولا يمرّ عليها حارس لأن الحارس القديم
يعدّ الأسماء الخاصة وحدها.

فالحارس يعدّ الطرق العامة في ``Library`` ويطلب لكل واحدة إما نداءً في
البرنامج، وإما إعفاءً بسبب مكتوب هنا. والإعفاءات التسعة اليوم مؤقّتة ومكتوب
سببها: القرار في إزالتها أو وصلها بباب ليس لي، وقد رُفع إلى Main.

والنداء يُقاس بـ``ast``: كل ``Name`` أو ``Attribute`` يحمل الاسم في ملفات
البرنامج. و``getattr(self, "الاسم")`` لا يراه العدّ، فمكانه الإعفاء.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# الأسماء المعفاة: الاسم ← السبب. بلا سبب مكتوب يسقط الحارس.
EXEMPT: dict[str, str] = {
    "load": "لا يناديها البرنامج؛ يمارسها اختبارها. القرار في إزالتها عند Main.",
    "missing_entries": "لا يناديها البرنامج؛ القرار في إزالتها أو وصلها بباب عند Main.",
    "hidden_entries": "لا يناديها البرنامج؛ القرار في إزالتها أو وصلها بباب عند Main.",
    "in_category": "لا يناديها البرنامج ولا اختبار؛ القرار في إزالتها عند Main.",
    "entries_in": "لا يناديها البرنامج؛ يمارسها اختبارها. القرار عند Main.",
    "without_duplicates": "لا يناديها البرنامج؛ يمارسها اختبارها. القرار عند Main.",
    "forget": "لا يناديها البرنامج؛ يمارسها اختبارها. القرار عند Main.",
    "count_thumb_failures": (
        "لا يناديها البرنامج؛ العدد يُقرأ من thumb_failure_map. القرار عند Main."
    ),
    "count_missing_thumbs": (
        "لا يناديها البرنامج؛ العدد يُقرأ من paths_without_thumbnail. القرار عند Main."
    ),
}


def program_files() -> list[Path]:
    files = [ROOT / "core.py", ROOT / "main.py", *sorted((ROOT / "ui").glob("*.py"))]
    files += sorted(
        path for path in ROOT.glob("*.py") if path.name not in ("core.py", "main.py")
    )
    return files


def public_methods(tree: ast.AST, class_name: str = "Library") -> list[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return [
                item.name
                for item in node.body
                if isinstance(item, ast.FunctionDef) and not item.name.startswith("_")
            ]
    raise AssertionError(f"الصنف {class_name} غير موجود")


def called_names(files: list[Path]) -> set[str]:
    names: set[str] = set()
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                names.add(node.attr)
            elif isinstance(node, ast.Name):
                names.add(node.id)
    return names


def dead_public_methods(files: list[Path]) -> list[str]:
    used = called_names(files)
    methods = public_methods(ast.parse((ROOT / "core.py").read_text(encoding="utf-8")))
    return [name for name in methods if name not in used]


def test_the_guard_reads_the_public_surface() -> None:
    """النطاق نفسه مقيس: 114 طريقة عامة وقت القياس."""
    methods = public_methods(ast.parse((ROOT / "core.py").read_text(encoding="utf-8")))
    assert len(methods) >= 110, len(methods)


def test_every_public_method_is_called_or_excused() -> None:
    offenders = [
        name for name in dead_public_methods(program_files()) if name not in EXEMPT
    ]
    assert not offenders, "طرق عامة لا يناديها البرنامج: " + "، ".join(offenders)


def test_every_exemption_has_a_reason_and_is_still_dead() -> None:
    dead = set(dead_public_methods(program_files()))
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"
        assert name in dead, f"إعفاء لطريقة صار البرنامج يناديها: {name}"


def test_the_rule_catches_a_dead_public_method(tmp_path: Path) -> None:
    """الضابط: طريقة عامة لا تُندَب تُعدّ ميتة، والتي تُندَب لا تُعدّ."""
    module = tmp_path / "core.py"
    module.write_text(
        "class Library:\n"
        "    def used(self):\n"
        "        return 1\n"
        "    def dead(self):\n"
        "        return 2\n",
        encoding="utf-8",
    )
    caller = tmp_path / "ui_thing.py"
    caller.write_text(
        "def go(library):\n    return library.used()\n", encoding="utf-8"
    )
    used = called_names([module, caller])
    methods = public_methods(ast.parse(module.read_text(encoding="utf-8")))
    assert [name for name in methods if name not in used] == ["dead"]
