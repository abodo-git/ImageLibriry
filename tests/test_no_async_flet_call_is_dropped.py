"""حارس: لا يُنادى شيء من Flet غير متزامن بلا انتظار ولا تسليم.

`scroll_to` و`Window.close` كانتا تُناديان مباشرةً فيُبنى كائن coroutine
ويُسقط، فلا يتحرك شيء ولا تُغلق النافذة — بلا خطأ ولا كلمة. أُصلح الموضعان،
وهذا الحارس يمنع عودة الصنف من باب جديد.

وقائمة الدوال غير المتزامنة **تُستخرج من حزمة Flet المثبّتة وقت الاختبار**،
لا تُكتب هنا: قائمة مكتوبة بيد تصير قديمة عند أول ترقية، فتحرس ما لم يعد
قائماً وتترك ما أُضيف.
"""

from __future__ import annotations

import importlib
import inspect
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [*sorted((ROOT / "ui").glob("*.py")), ROOT / "main.py"]

# مستقبِلات ليست من Flet: إغلاق اتصال فهرس، ملف، مقبض نظام، كائنات البرنامج
# نفسها. كل واحدة مكتوبة بسببها، ويُقاس أن القائمة لا تتضخّم بلا سبب.
NOT_FLET = {
    "os": "مقبض نظام (os.close)",
    "previous": "اتصال فهرس SQLite",
    "self.view": "نافذة البرنامج لا عنصر Flet",
    "self.recorder": "مسجّل البرنامج لا عنصر Flet",
}

FLET_MODULES = (
    "flet.controls.page",
    "flet.controls.core",
    "flet.controls.material",
    "flet.controls.services",
    "flet.controls.dialog_control",
    "flet.controls.base_control",
)


def flet_async_names() -> set[str]:
    """أسماء دوال Flet غير المتزامنة، من الحزمة المثبّتة الآن."""
    names: set[str] = set()
    for module_name in FLET_MODULES:
        module = importlib.import_module(module_name)
        for attr in dir(module):
            candidate = getattr(module, attr)
            if not inspect.isclass(candidate):
                continue
            for name, member in inspect.getmembers(candidate, predicate=inspect.isfunction):
                if inspect.iscoroutinefunction(member) and not name.startswith("_"):
                    names.add(name)
    return names


def dropped_calls(text: str, names: set[str]) -> list[str]:
    """نداءات `receiver.name(` لأسماء غير متزامنة ومستقبِلها ليس من Flet."""
    pattern = re.compile(
        r"(?P<receiver>[A-Za-z_][\w\.]*?)\.(?P<name>" + "|".join(sorted(names)) + r")\("
    )
    found: list[str] = []
    for match in pattern.finditer(text):
        if match.group("receiver") in NOT_FLET:
            continue
        found.append(match.group(0))
    return found


def test_the_list_comes_from_the_installed_package() -> None:
    names = flet_async_names()
    assert "scroll_to" in names and "close" in names, sorted(names)
    assert "launch_url" in names, "القائمة استُخرجت ناقصة، فالحارس يمرّ بلا معنى"


def test_no_source_calls_an_async_flet_method_directly() -> None:
    names = flet_async_names()
    offenders: list[str] = []
    for path in SOURCES:
        for call in dropped_calls(path.read_text(encoding="utf-8"), names):
            offenders.append(f"{path.name}: {call}")
    assert offenders == [], (
        "نداء غير متزامن بلا انتظار ولا تسليم (يُسلَّم عبر page.run_task): " + ", ".join(offenders)
    )


def test_the_guard_catches_a_dropped_call() -> None:
    """ضابط: سطر من الشكل الذي أُصلح يُسقط الحارس."""
    names = flet_async_names()
    bad = "on_click=lambda _event: page.window.close()\n"
    good = "page.run_task(page.window.close)\n"
    assert dropped_calls(bad, names) == ["page.window.close("]
    assert dropped_calls(good, names) == []


def test_every_allowed_receiver_says_why() -> None:
    for receiver, reason in NOT_FLET.items():
        assert reason.strip(), receiver
