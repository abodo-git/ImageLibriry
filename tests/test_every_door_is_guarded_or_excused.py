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

# العائلة كلها: ``show_*``، ``open_*``، وأجسامها ``_open_*``، والحوارات
# ``_*_dialog``/``_*_sheet``. النطاق كان ``_trash_dialog`` وحدها، فكان الحارس
# يعدّ نصف الأبواب ويحرس نصفها — وهو الدرس نفسه: ما لا يُعدّ يُنسى.
DOOR = re.compile(
    r"^(show_[a-z_]+|open_[a-z_]+|_open_[a-z_]+|_[a-z_]+_dialog|_[a-z_]+_sheet|_trash_dialog)$"
)

# سلاسل تقرأ الفهرس. الباب الذي يقرأها قبل بناء شاشته لا بد أن يقول فشله.
INDEX = ("self.library.", "self._library.", "self.store.")
TRIO = {"OSError", "ValueError", "sqlite3.Error"}

# الأبواب المعفاة: الاسم ← السبب. بلا سبب مكتوب يسقط الحارس.
EXEMPT: dict[str, str] = {
    "open_dialog": (
        "بدائي لا باب: يعرض حواراً جاهزاً بلا قراءة من الفهرس، وكل منادٍ له "
        "باب محروس (show_library، show_detail، _trash_dialog، الحوارات). "
        "حارسه عند منادِيه، ولو حُرس هنا لَقيل «تعذّر فتح الحوار» عن حوار لم "
        "يُبنَ بعد."
    ),
}


def caught_names(handlers: list[ast.ExceptHandler]) -> set[str]:
    caught: set[str] = set()
    for handler in handlers:
        kind = handler.type
        items = kind.elts if isinstance(kind, ast.Tuple) else [kind]
        for item in items:
            if isinstance(item, ast.Name):
                caught.add(item.id)
            elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
                caught.add(f"{item.value.id}.{item.attr}")
    return caught


def speaks(handlers: list[ast.ExceptHandler]) -> bool:
    """الثلاثة معاً، أو ``Exception``: كلاهما يقول الفشل بدل أن يُسقطه."""
    caught = caught_names(handlers)
    return caught >= TRIO or "Exception" in caught


def is_guarded(fn: ast.FunctionDef) -> bool:
    """الشكل المحروس: ``try: self._body(...)`` و``except`` يلتقط ما يُقال."""
    for node in fn.body:
        if not isinstance(node, ast.Try):
            continue
        if not speaks(node.handlers):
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


def unguarded_index_reads(fn: ast.FunctionDef) -> list[str]:
    """قراءات الفهرس في جسم الباب التي لا يحيط بها ``try`` يقول فشله.

    الشكل المحروس كله (``is_guarded``) أحد طريقين؛ والثاني أن يكون كل خوان
    داخل ``try`` يلتقط الثلاثة — كما في الحوارات التي تقرأ في زرّها لا في
    بنائها. وما لم يكن في واحد من الاثنين يخرج من المعالج بلا كلمة.
    """
    found: list[str] = []

    def walk(node: ast.AST, protected: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Try):
                inner = protected or speaks(child.handlers)
                for statement in child.body:
                    walk(statement, inner)
                for handler in child.handlers:
                    walk(handler, protected)
                for statement in list(child.orelse) + list(child.finalbody):
                    walk(statement, protected)
                continue
            if isinstance(child, ast.Attribute) and not protected:
                chain = ast.unparse(child)
                if chain.startswith(INDEX):
                    found.append(chain)
            walk(child, protected)

    walk(fn, False)
    return sorted(set(found))


def guarded_inner_calls(tree: ast.AST) -> set[str]:
    """أسماء الأبواب الداخلية التي يُناديها باب محروس داخل ``try`` محروس.

    ``open_import_dialog`` يحرس ``self._open_import_dialog()``؛ فالجسم الداخلي
    محروس عند منادِيه، ولا يُطلب منه حارس ثانٍ — لكن يُطلب أن يكون المنادي
    نفسه محروساً، وإلا سقط الاثنان.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for statement in node.body:
            if not isinstance(statement, ast.Try) or not speaks(statement.handlers):
                continue
            for inner in statement.body:
                call = inner.value if isinstance(inner, ast.Expr) else None
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)
                    and call.func.value.id == "self"
                ):
                    names.add(call.func.attr)
    return names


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
    """كل باب يقرأ الفهرس محروس: بنفسه، أو بقراءاته، أو عند منادِيه المحروس."""
    offenders: list[str] = []
    covered: set[str] = set()
    for path in sorted(UI.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        covered |= guarded_inner_calls(tree)
        # ``base.py`` يعلن أبواباً (``raise NotImplementedError``) وينفّذ غيرها
        # (``open_single_crop``)؛ الإعلانات لا تُعدّ، والمنفَّذ يُعدّ ويُحرس.
        for name, fn in doors_in(tree):
            if is_guarded(fn) or name in EXEMPT or name in covered:
                continue
            if not unguarded_index_reads(fn):
                continue
            offenders.append(f"{path.name}:{fn.lineno} {name} {unguarded_index_reads(fn)}")
    assert not offenders, "أبواب تقرأ الفهرس بلا حارس: " + "، ".join(offenders)


def test_the_counted_doors_include_the_families_that_were_missed() -> None:
    """العدّ نفسه مقيس: العائلة التي كانت خارج النطاق تُعدّ اليوم.

    قيس (14:28): 32 باباً بعد التوسيع، منها 12 تقرأ الفهرس — و``_move_dialog``
    و``_open_link_dialog`` و``_delete_category_dialog`` و``_open_colour_item``
    كانت تقرأه بلا حارس، فلا تقول كلمة إن كان الفهرس مشغولاً.
    """
    doors: list[str] = []
    reading: list[str] = []
    for path in sorted(UI.glob("*.py")):
        for name, fn in doors_in(ast.parse(path.read_text(encoding="utf-8"))):
            doors.append(f"{path.name}:{name}")
            if unguarded_index_reads(fn) or is_guarded(fn):
                reading.append(f"{path.name}:{name}")
    assert len(doors) >= 25, doors
    assert len(reading) >= 12, reading
    joined = " ".join(doors)
    for wanted in (
        "_move_dialog",
        "_open_link_dialog",
        "_delete_category_dialog",
        "_open_colour_item",
        "_show_trash_dialog",
    ):
        assert wanted in joined, wanted


def test_the_rule_catches_a_dialog_that_reads_the_index_bare() -> None:
    """الضابط: حوار يقرأ الفهرس بلا ``try`` يسقط، ونفسه داخل ``try`` يمرّ."""
    bare = ast.parse(
        "def _move_dialog(self, entry):\n"
        "    current = self.library.folder_of(entry.rel_path)\n"
        "    self.open_dialog(dialog)\n"
    )
    fn = doors_in(bare)[0][1]
    assert unguarded_index_reads(fn) == ["self.library.folder_of"]
    assert not is_guarded(fn)
    inside = ast.parse(
        "def _move_dialog(self, entry):\n"
        "    try:\n"
        "        current = self.library.folder_of(entry.rel_path)\n"
        "    except (OSError, ValueError, sqlite3.Error) as exc:\n"
        "        self._error(exc)\n"
        "        return\n"
        "    self.open_dialog(dialog)\n"
    )
    assert unguarded_index_reads(doors_in(inside)[0][1]) == []
    # وجسم يناديه باب محروس: محروس عند منادِيه، لا عند نفسه.
    body = ast.parse(
        "def open_thing(self):\n"
        "    try:\n"
        "        self._open_thing()\n"
        "    except (OSError, ValueError, sqlite3.Error) as exc:\n"
        "        self._error(exc)\n"
        "def _open_thing(self):\n"
        "    self.library.all_entries()\n"
    )
    assert "_open_thing" in guarded_inner_calls(body)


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
