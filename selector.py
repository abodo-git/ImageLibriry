"""اختيار منطقة من الشاشة بنافذة tkinter، كما في برنامجه task_check تماماً.

نافذة واحدة بملء الشاشة، فوق كل شيء، بشفافية كاملة النافذة ``-alpha`` ورمادية،
مؤشر تصويب، ومستطيل أحمر بخط 3 على الـcanvas. الضغط والسحب والإفلات على الـcanvas،
وEsc أو الزر الأيمن يلغيان، وتُدمَّر النافذة عند الانتهاء ثم يُصوَّر.

لماذا ليس طبقة Flet: نافذة Flet شفافة بألفا صفر في كل بكسل، وويندوز يمرّر الفأر
عبر بكسل ألفاه صفر، فسحبه حدّد 12 ملفاً في Explorer تحتها. نافذة tk بألفا
النافذة كلها تستقبل الفأر في كل مكان، وبها يعمل برنامجه عنده.
"""

from __future__ import annotations

import contextlib
from typing import Any

# شفافية النافذة كلها: قيمة برنامجه. ثابت واحد.
ALPHA = 0.3
OUTLINE = "red"
OUTLINE_WIDTH = 3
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


def select_region(
    *, alpha: float = ALPHA, tk_module: Any = None, give_up_ms: int = GIVE_UP_MS
) -> Box | None:
    """يعرض النافذة ويعيد المنطقة بالبكسل الفعلي، أو None عند الإلغاء.

    يجب أن يُنادى من الخيط نفسه الذي يُستعمل فيه tk، وبعد أن تصير العملية واعية
    بالدقة كي تكون الإحداثيات فعلية. تُدمَّر النافذة قبل أن تعود الدالة.
    """
    tk = tk_module
    if tk is None:
        import tkinter as tk  # noqa: PLC0415 - يُستورد عند الحاجة فقط

    result: dict[str, Box | None] = {"box": None}
    start: dict[str, int | None] = {"x": None, "y": None}
    outline: dict[str, Any] = {"id": None}

    root = tk.Tk()
    try:
        root.attributes("-fullscreen", True)
        root.attributes("-alpha", alpha)
        root.configure(bg="gray")
        root.attributes("-topmost", True)
        root.focus_force()
        canvas = tk.Canvas(root, bg="gray", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill=tk.BOTH, expand=True)

        def on_press(event: Any) -> None:
            start["x"], start["y"] = event.x_root, event.y_root

        def on_drag(event: Any) -> None:
            if start["x"] is None or start["y"] is None:
                return
            if outline["id"] is not None:
                canvas.delete(outline["id"])
            outline["id"] = canvas.create_rectangle(
                start["x"] - root.winfo_rootx(),
                start["y"] - root.winfo_rooty(),
                event.x_root - root.winfo_rootx(),
                event.y_root - root.winfo_rooty(),
                outline=OUTLINE,
                width=OUTLINE_WIDTH,
            )

        def finish(box: Box | None) -> None:
            result["box"] = box
            # النافذة قد تكون دُمّرت من مسار آخر (Escape ثم نقرة): الإغلاق
            # المطلوب وقع بالفعل، والتكرار يُرفض.
            with contextlib.suppress(Exception):
                root.destroy()

        def on_release(event: Any) -> None:
            if start["x"] is None or start["y"] is None:
                return
            box = normalise((start["x"], start["y"]), (event.x_root, event.y_root))
            start["x"] = start["y"] = None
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
        # تنظيف أخير: قد يكون ما دُمّر قبل قليل، والمهم ألا يبقى إطار مفتوحاً
        # إن انتهى المنتقي بلا إغلاق.
        with contextlib.suppress(Exception):
            root.destroy()
    return result["box"]


def select_point(
    *, alpha: float = ALPHA, tk_module: Any = None, give_up_ms: int = GIVE_UP_MS
) -> tuple[int, int] | None:
    """نقطة واحدة: نقرة واحدة تعيد البكسل الذي تحتها، أو None عند الإلغاء.

    لا مستطيل ولا حدّ أدنى: التقاط لون يعني بكسل واحد. والمنطقة لا تضمن لوناً
    واحداً أبداً، فطلبُها كان يعطي رسالة خطأ بدل لون.
    """
    tk = tk_module
    if tk is None:
        import tkinter as tk  # noqa: PLC0415 - يُستورد عند الحاجة فقط

    result: dict[str, tuple[int, int] | None] = {"point": None}

    root = tk.Tk()
    try:
        root.attributes("-fullscreen", True)
        root.attributes("-alpha", alpha)
        root.configure(bg="gray")
        root.attributes("-topmost", True)
        root.focus_force()
        canvas = tk.Canvas(root, bg="gray", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill=tk.BOTH, expand=True)

        def finish(point: tuple[int, int] | None) -> None:
            result["point"] = point
            # كما في منتقي المنطقة: الإغلاق قد وقع من Escape أو من المؤقت.
            with contextlib.suppress(Exception):
                root.destroy()

        def on_click(event: Any) -> None:
            finish((int(event.x_root), int(event.y_root)))

        canvas.bind("<ButtonPress-1>", on_click)
        canvas.bind("<Button-3>", lambda _event: finish(None))
        root.bind("<Escape>", lambda _event: finish(None))
        root.after(give_up_ms, lambda: finish(None))
        root.wait_window()
    finally:
        # تنظيف أخير كما في منتقي المنطقة، لا شرط لنجاح الالتقاط.
        with contextlib.suppress(Exception):
            root.destroy()
    return result["point"]
