"""اختيار منطقة من الشاشة بنافذة tkinter، كما في برنامجه الذي يعمل على جهازه.

لماذا ليس طبقة Flet: نافذة Flet شفافة بألفا صفر في كل بكسل، وويندوز يمرّر
الفأر عبر بكسل ألفاه صفر، فسحبه كان يحدّد ملفات Explorer تحتها. نافذة tk
بشفافية كاملة النافذة (``-alpha``) تستقبل الفأر في كل مكان، وهي الطريقة التي
يعمل بها برنامجه (task_check) عنده.

المستطيل المرئي لا يُرسم داخل هذه النافذة: قيمة ``-alpha`` تضرب كل ما فيها،
فعند قيمة منخفضة يختفي المستطيل معها. يُرسم بأربع نوافذ رفيعة فوقها، تقع
خارج المستطيل بحيث لا تغطي بكسل المؤشر أبداً، فلا تأخذ الفأر من نافذة السحب.
"""

from __future__ import annotations

import contextlib
from typing import Any

# شفافية النافذة كلها. قيمته 0.3 في برنامجه (رمادي خفيف مرئي)؛ ما يقارب الصفر
# لا يُرى لكنه يبقى يستقبل الفأر. ثابت واحد يُغيَّر في مكان واحد.
ALPHA = 0.3
EDGE = 3
EDGE_COLOUR = "#F97316"
MIN_SIDE = 5
# مهلة أمان: لا نافذة تبقى على الشاشة أكثر من هذا مهما حدث.
GIVE_UP_MS = 120_000

Box = tuple[int, int, int, int]


def normalise(start: tuple[int, int], end: tuple[int, int]) -> Box | None:
    """(left, top, right, bottom) من نقطتين، أو None إن كان أصغر من الحد."""
    left, right = sorted((start[0], end[0]))
    top, bottom = sorted((start[1], end[1]))
    if right - left < MIN_SIDE or bottom - top < MIN_SIDE:
        return None
    return (left, top, right, bottom)


def edge_geometries(box: Box, edge: int = EDGE) -> list[tuple[int, int, int, int]]:
    """أربع نوافذ (x, y, w, h) خارج المستطيل، لا تلمس أي بكسل منه.

    المؤشر دائماً على حافة المستطيل (هو أحد طرفي السحب)، فما وقع خارج الحافة
    بمقدار بكسل لا يكون تحت المؤشر، ولا تأخذ النافذة الرفيعة الفأر.
    """
    left, top, right, bottom = box
    width = right - left + 1
    height = bottom - top + 1
    return [
        (left - edge, top - edge, width + 2 * edge, edge),  # أعلى
        (left - edge, bottom + 1, width + 2 * edge, edge),  # أسفل
        (left - edge, top, edge, height),  # يسار
        (right + 1, top, edge, height),  # يمين
    ]


def contains(geometry: tuple[int, int, int, int], point: tuple[int, int]) -> bool:
    x, y, width, height = geometry
    return x <= point[0] < x + width and y <= point[1] < y + height


def select_region(
    *, alpha: float = ALPHA, tk_module: Any = None, give_up_ms: int = GIVE_UP_MS
) -> Box | None:
    """يعرض نافذة ملء الشاشة ويعيد المنطقة بالبكسل الفعلي، أو None عند الإلغاء.

    Esc والزر الأيمن يلغيان. يجب أن يُنادى من الخيط نفسه الذي يُستعمل فيه
    tk، وأن تكون العملية واعية بالدقة قبل ذلك كي تكون الإحداثيات فعلية.
    """
    tk = tk_module
    if tk is None:
        import tkinter as tk  # noqa: PLC0415 - يُستورد عند الحاجة فقط

    result: dict[str, Box | None] = {"box": None}
    state: dict[str, Any] = {"start": None, "edges": []}

    root = tk.Tk()
    try:
        root.attributes("-fullscreen", True)
        root.attributes("-alpha", alpha)
        root.configure(bg="gray")
        root.attributes("-topmost", True)
        root.focus_force()
        canvas = tk.Canvas(root, bg="gray", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill=tk.BOTH, expand=True)

        def destroy_edges() -> None:
            for edge in state["edges"]:
                with contextlib.suppress(Exception):
                    edge.destroy()
            state["edges"] = []

        def draw(box: Box) -> None:
            geometries = edge_geometries(box)
            if not state["edges"]:
                for _ in geometries:
                    edge = tk.Toplevel(root)
                    edge.overrideredirect(True)
                    edge.attributes("-topmost", True)
                    edge.configure(bg=EDGE_COLOUR)
                    state["edges"].append(edge)
            for edge, (x, y, w, h) in zip(state["edges"], geometries, strict=True):
                edge.geometry(f"{max(w, 1)}x{max(h, 1)}+{x}+{y}")

        def finish(box: Box | None) -> None:
            result["box"] = box
            destroy_edges()
            with contextlib.suppress(Exception):
                root.destroy()

        def on_press(event: Any) -> None:
            state["start"] = (event.x_root, event.y_root)

        def on_drag(event: Any) -> None:
            if state["start"] is None:
                return
            box = normalise(state["start"], (event.x_root, event.y_root))
            if box is not None:
                draw(box)

        def on_release(event: Any) -> None:
            if state["start"] is None:
                return
            box = normalise(state["start"], (event.x_root, event.y_root))
            state["start"] = None
            if box is not None:
                finish(box)

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        canvas.bind("<Button-3>", lambda _event: finish(None))
        root.bind("<Escape>", lambda _event: finish(None))
        root.after(give_up_ms, lambda: finish(None))
        root.wait_window()
    finally:
        for edge in state["edges"]:
            with contextlib.suppress(Exception):
                edge.destroy()
        with contextlib.suppress(Exception):
            root.destroy()
    return result["box"]
