"""حارس: لا يُنادى شيء من Flet غير متزامن بلا انتظار ولا تسليم.

`scroll_to` و`Window.close` كانتا تُناديان مباشرةً فيُبنى كائن coroutine
ويُسقط، فلا يتحرك شيء ولا تُغلق النافذة — بلا خطأ ولا كلمة. أُصلح الموضعان،
وهذا الحارس يمنع عودة الصنف من باب جديد.

وقائمة الدوال غير المتزامنة **تُستخرج من حزمة Flet المثبّتة وقت الاختبار**
(كل وحدات `flet.controls`)، لا تُكتب هنا: قائمة مكتوبة بيد تصير قديمة عند أول
ترقية، فتحرس ما لم يعد قائماً وتترك ما أُضيف.

والحدّ المكتوب: المسح يقع على مستقبِلات نعرف أنها عناصر Flet في هذا البرنامج
(``FLET_RECEIVERS``) لأن الاسم وحده لا يكفي — ``get`` و``set`` و``clear``
و``open`` أسماء دوال غير متزامنة في خدمات Flet، وهي أيضاً أسماء dict وset
وImage في الكود نفسه. فالحارس يحرس ما يُقاس، ولا يدّعي أنه يمسح كل سطر.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import re
from pathlib import Path

import flet.controls as flet_controls

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [*sorted((ROOT / "ui").glob("*.py")), ROOT / "main.py"]

# مستقبِلات هي عناصر Flet في هذا البرنامج، وكل واحدة بسببها. ما ليس هنا لا
# يُمسح: كائنات البرنامج نفسها (self.view, self.recorder) وdicts وImage.
FLET_RECEIVERS = {
    "page": "كائن الصفحة",
    "self.page": "كائن الصفحة",
    "page.window": "نافذة Flet",
    "window": "نافذة Flet",
    "self.page.window": "نافذة Flet",
    "self.grid": "Column الشبكة",
    "self.list_area": "Column القائمة",
    "self.search_field": "خانة البحث",
    "clipboard": "حافظة Flet",
    "self._clipboard": "حافظة Flet",
    "file_picker": "منتقي الملفات",
    "self.file_picker": "منتقي الملفات",
}


def flet_async_names() -> set[str]:
    """أسماء دوال Flet غير المتزامنة، من الحزمة المثبّتة الآن."""
    names: set[str] = set()
    for module_info in pkgutil.walk_packages(
        flet_controls.__path__, prefix="flet.controls."
    ):
        try:
            module = importlib.import_module(module_info.name)
        except Exception:  # pragma: no cover - وحدة لا تُستورد هنا
            continue
        for attr in dir(module):
            candidate = getattr(module, attr)
            if not inspect.isclass(candidate):
                continue
            for name, member in inspect.getmembers(
                candidate, predicate=inspect.isfunction
            ):
                if inspect.iscoroutinefunction(member) and not name.startswith("_"):
                    names.add(name)
    return names


def dropped_calls(text: str, names: set[str]) -> list[str]:
    """نداءات مباشرة لدوال غير متزامنة على مستقبِل من Flet، بلا `await`."""
    pattern = re.compile(
        r"(?P<receiver>[A-Za-z_][\w\.]*?)\.(?P<name>" + "|".join(sorted(names)) + r")\("
    )
    found: list[str] = []
    for match in pattern.finditer(text):
        if match.group("receiver") not in FLET_RECEIVERS:
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        before = text[line_start : match.start()]
        if "await " in before:
            continue
        found.append(match.group(0))
    return found


def test_the_list_comes_from_the_installed_package() -> None:
    names = flet_async_names()
    assert {"scroll_to", "close", "launch_url", "set"} <= names, sorted(names)[:20]
    assert len(names) > 50, f"القائمة استُخرجت ناقصة: {len(names)}"


def test_no_source_calls_an_async_flet_method_directly() -> None:
    names = flet_async_names()
    offenders: list[str] = []
    for path in SOURCES:
        for call in dropped_calls(path.read_text(encoding="utf-8"), names):
            offenders.append(f"{path.name}: {call}")
    assert offenders == [], (
        "نداء غير متزامن بلا انتظار ولا تسليم (يُسلَّم عبر page.run_task): "
        + ", ".join(offenders)
    )


def test_the_guard_catches_both_shapes_that_were_found() -> None:
    """ضابط: الشكلان اللذان أُصلحا يُسقطان الحارس، والمُصلَح يمرّ."""
    names = flet_async_names()
    assert dropped_calls("on_click=lambda _: page.window.close()\n", names) == [
        "page.window.close("
    ]
    assert dropped_calls("self.grid.scroll_to(offset=5)\n", names) == [
        "self.grid.scroll_to("
    ]
    assert dropped_calls("page.run_task(page.window.close)\n", names) == []
    assert dropped_calls("self.grid.scroll_to(offset=5)  # await\n", names) != []
    assert dropped_calls("await clipboard.set(value)\n", names) == []


def test_every_receiver_says_why() -> None:
    for receiver, reason in FLET_RECEIVERS.items():
        assert reason.strip(), receiver
