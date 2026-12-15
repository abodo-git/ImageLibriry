"""قاعدة: كل باب شاشة محروس أو معفى بسبب مكتوب — تُعدّ الأبواب لا تُتذكّر.

قيس (09:02، طلب Main): حُرست خمسة أبواب واحداً واحداً (بناء المكتبة، وبناء
التفاصيل، والسلة، ونموذج الإضافة، وإقلاع البرنامج)، وكل واحد منها انكشف بعد أن
ظهر عيبه. وهذا نفس درس جدول الدفعات: ما يُعدّ يدوياً ينسى.

فالحارس يقرأ `ui/` بـ``ast`` ويعدّ دوال الأبواب (اسمها ``show_…``، أو
``open_…_dialog``، أو ``_trash_dialog``)، ويطلب لكل واحدة إما الشكل المحروس
(جسمها ``try`` ينادي ``self._<الاسم>`` و``except`` يلتقط الثلاثة أو
``Exception``)، وإما إعفاءً بسبب مكتوب هنا.

ولماذا لا يُحرس مدخل واحد في Flet: Flet لا يمرّر أحداث العناصر إلى دالة توزيع
نكتبها. ``ft.run(main)`` يسلّم ``page``، ثم ينادي الجلسة داخل الحزمة معالج
العنصر نفسه (``on_click=…``) — ولا نقطة واحدة في كودنا تمرّ منها كل الأحداث.
فيُحرس كل باب، ويُعدّ الحارس الأبواب.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui"

DOOR = re.compile(r"^(show_[a-z_]+|open_[a-z_]+|_trash_dialog)$")

# الأبواب المعفاة: الاسم ← السبب. بلا سبب مكتوب يسقط الحارس.
EXEMPT: dict[str, str] = {
    "open_dialog": (
        "بدائي لا باب: يعرض حواراً جاهزاً بلا قراءة من الفهرس، وكل منادٍ له "
        "باب محروس (show_library، show_detail، _trash_dialog، الحوارات). "
        "حارسه عند منادِيه، ولو حُرس هنا لَقيل «تعذّر فتح الحوار» عن حوار لم "
        "يُبنَ بعد."
    ),
}


def is_guarded(fn: ast.FunctionDef) -> bool:
    """الشكل المحروس: ``try: self._body(...)`` و``except`` يلتقط ما يُقال."""
    for node in fn.body:
        if not isinstance(node, ast.Try):
            continue
        caught: set[str] = set()
        for handler in node.handlers:
            kind = handler.type
            items = kind.elts if isinstance(kind, ast.Tuple) else [kind]
            for item in items:
                if isinstance(item, ast.Name):
                    caught.add(item.id)
                elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
                    caught.add(f"{item.value.id}.{item.attr}")
        # الثلاثة معاً، أو ``Exception``: كلاهما يقول الفشل بدل أن يُسقطه.
        trio = {"OSError", "ValueError", "sqlite3.Error"}
        if not (trio <= caught or "Exception" in caught):
            continue
        for statement in node.body:
            call = statement.value if isinstance(statement, ast.Expr) else None
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
                and call.func.attr.startswith("_")
            ):
                return True
    return False


def is_declaration(fn: ast.FunctionDef) -> bool:
    """إعلان لا تنفيذ: جسمه ``raise NotImplementedError`` وحده (``ui/base.py``)."""
    body = [node for node in fn.body if not isinstance(node, ast.Expr)]
    return len(body) == 1 and isinstance(body[0], ast.Raise)


def doors_in(tree: ast.AST) -> list[tuple[str, ast.FunctionDef]]:
    found: list[tuple[str, ast.FunctionDef]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and DOOR.match(node.name):
            if is_declaration(node):
                continue
            found.append((node.name, node))
    return found


def test_the_guard_reads_the_whole_tree() -> None:
    """النطاق نفسه مقيس: حارس يقرأ نصف الشجرة يحرس نصفها."""
    files = sorted(UI.glob("*.py"))
    assert len(files) >= 10, len(files)
    names = [
        name
        for path in files
        for name, _ in doors_in(ast.parse(path.read_text(encoding="utf-8")))
    ]
    # الأبواب المعروفة، وأربعة منها على الأقل محروسة اليوم.
    assert "show_library" in names and "show_detail" in names and "_trash_dialog" in names


def test_the_guard_catches_an_unguarded_door() -> None:
    """الضابط: باب بلا حارس يسقط، وباب محروس يمرّ."""
    bare = ast.parse("def show_thing(self):\n    self._body()\n")
    assert not is_guarded(doors_in(bare)[0][1])
    guarded = ast.parse(
        "def show_thing(self):\n"
        "    try:\n"
        "        self._body()\n"
        "    except (OSError, ValueError, sqlite3.Error) as exc:\n"
        "        self._error(exc)\n"
    )
    assert is_guarded(doors_in(guarded)[0][1])


def test_every_door_is_guarded_or_excused() -> None:
    offenders: list[str] = []
    # ``base.py`` يعلن أبواباً (``raise NotImplementedError``) وينفّذ غيرها
    # (``open_single_crop``)؛ الإعلانات لا تُعدّ، والمنفَّذ يُعدّ ويُحرس.
    for path in sorted(UI.glob("*.py")):
        for name, fn in doors_in(ast.parse(path.read_text(encoding="utf-8"))):
            if is_guarded(fn) or name in EXEMPT:
                continue
            offenders.append(f"{path.name}:{fn.lineno} {name}")
    assert not offenders, "أبواب بلا حارس ولا إعفاء: " + "، ".join(offenders)


def test_every_exemption_has_a_reason_and_a_door() -> None:
    names = {
        name
        for path in UI.glob("*.py")
        for name, _ in doors_in(ast.parse(path.read_text(encoding="utf-8")))
    }
    for name, reason in EXEMPT.items():
        assert reason.strip(), f"إعفاء بلا سبب: {name}"
        assert name in names, f"إعفاء لباب غير موجود: {name}"


def test_every_file_read_names_its_encoding() -> None:
    """قراءة ملف نصّي بلا ترميز تفشل على ويندوز وحده: cp1252 لا يقرأ العربية.

    قيس في بوابة ويندوز (07:08، العهد e1391d3): ``UnicodeDecodeError: 'charmap'
    codec can't decode byte 0x81`` — سطر في هذا الملف كان يقرأ ملفاً عربياً بلا
    ``encoding``. الاختبار كان أخضر على لينكس وأحمر على ويندوز، لأن الترميز
    الافتراضي هناك ليس UTF-8.
    """
    root = UI.parent
    offenders: list[str] = []
    for folder in ("tests", "ui"):
        for path in sorted((root / folder).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name not in ("read_text", "write_text"):
                    continue
                if not any(word.arg == "encoding" for word in node.keywords):
                    offenders.append(f"{path.name}:{node.lineno} {name}")
    for path in (root / "core.py", root / "main.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in ("read_text", "write_text") and not any(
                    word.arg == "encoding" for word in node.keywords
                ):
                    offenders.append(f"{path.name}:{node.lineno} {name}")
    assert not offenders, "قراءة بلا ترميز: " + "، ".join(offenders)
