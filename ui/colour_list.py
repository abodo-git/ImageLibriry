"""«أقرب الصور لوناً»: مكان واحد يبني القسم، فيقرأه التفاصيل والالتقاط معاً.

الخيارات التي يرثها الالتقاط من التفاصيل ليست شبيهة بها: هي هي. العنوان
والعدد والشرائح والشريط تُبنى هنا، فمن يعدّل صيغة العدد أو معنى الرقم يعدّل
الاثنين بضربة واحدة، ولا تفترق القائمتان بعد اليوم.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

import flet as ft

from core import COLOUR_THRESHOLD_MAX, COLOUR_THRESHOLD_MIN, photo_count
from ui.theme import BORDER, MUTED, TEXT

COLOUR_MEANING = (
    "الرقم مسافة لونية: أصغرها أقرب. والنسخة تُثبت بالبصمة الكاملة لا باللون."
)
PENDING_NOTE = "لم تُحسب بصمة هذه الصورة بعد؛ تُحسب في الخلف وتظهر هنا بعدها."


class ColourItem(NamedTuple):
    """صورة في القائمة: ما يُعرض منها، وما يُفتح عند الضغط."""

    rel_path: str
    name: str
    source: str
    distance: float


def heading_text(count: int, threshold: float) -> str:
    """العنوان كما يُقرأ: عدد في قوسين، أو «لا صورة داخل 10» بدل صفر مجرّد."""
    if count <= 0:
        return f"لا صورة داخل {threshold:.0f}"
    return f"أقرب الصور لوناً ({photo_count(count)})"


def threshold_row(
    threshold: float, on_change: Callable[[float], None] | None
) -> ft.Row:
    """«حد التشابه» وشريطه ورقمه: صف واحد في التفاصيل والالتقاط.

    ``on_change`` يستقبل الرقم لا الحدث: من يعيد البحث يحتاج الرقم، ومن يحفظ
    التعديل المؤقت يحتاج الرقم، ولا أحد يحتاج كائن الحدث.
    """

    def changed(event: Any) -> None:
        if on_change is not None:
            on_change(float(event.control.value))

    return ft.Row(
        [
            ft.Text("حد التشابه", size=11, color=MUTED),
            ft.Slider(
                min=COLOUR_THRESHOLD_MIN,
                max=COLOUR_THRESHOLD_MAX,
                divisions=int(COLOUR_THRESHOLD_MAX - COLOUR_THRESHOLD_MIN),
                value=threshold,
                label="{value}",
                width=180,
                on_change_end=changed,
            ),
            ft.Text(f"{threshold:.0f}", size=11, color=MUTED, width=22),
        ],
        spacing=4,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def colour_chip(item: ColourItem, on_open: Callable[[str], None]) -> ft.Control:
    """صورة قريبة في اللون: تُفتح عند الضغط، ولا تُحدَّد بشيء."""
    return ft.Container(
        on_click=lambda _event, rel=item.rel_path: on_open(rel),
        tooltip=f"المسافة اللونية {item.distance:.1f}",
        bgcolor="#F8FAFC",
        border=ft.Border.all(1, BORDER),
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=8, vertical=6),
        content=ft.Row(
            [
                ft.Container(
                    width=34,
                    height=34,
                    border_radius=8,
                    clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                    image=ft.DecorationImage(src=item.source, fit=ft.BoxFit.COVER),
                ),
                ft.Column(
                    [
                        ft.Text(
                            item.name,
                            size=11,
                            color=TEXT,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            width=130,
                        ),
                        # الرقم مرئي لا في تلميح: 0.6 و9.4 ليسا الشيء نفسه.
                        ft.Text(f"{item.distance:.1f}", size=10, color=MUTED, width=130),
                    ],
                    spacing=0,
                    tight=True,
                ),
            ],
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            tight=True,
        ),
    )


def colour_panel(
    items: list[ColourItem],
    *,
    threshold: float,
    on_open: Callable[[str], None],
    on_threshold: Callable[[float], None] | None = None,
    pending: bool = False,
    slider: bool = True,
    wrap: bool = False,
    icon_size: int = 16,
    title_size: int = 12,
    note: str = COLOUR_MEANING,
) -> list[ft.Control]:
    """القسم كاملاً: العنوان، والملاحظة، والشرائح.

    ``pending`` ليست «لا شيء يشبهها»: البصمة لم تُحسب بعد، وقول ذلك يمنع
    قراءة غياب القائمة كحكم على الصورة.
    """
    if pending:
        title = "أقرب الصور لوناً"
        shown_note = PENDING_NOTE
    else:
        title = heading_text(len(items), threshold)
        shown_note = note
    header: list[ft.Control] = [
        ft.Icon(ft.Icons.PALETTE_OUTLINED, size=icon_size, color=MUTED),
        ft.Text(title, size=title_size, weight=ft.FontWeight.W_600, color=TEXT),
    ]
    if slider:
        header.extend([ft.Container(expand=True), threshold_row(threshold, on_threshold)])
    chips = [colour_chip(item, on_open) for item in items]
    lines: list[ft.Control] = [
        ft.Row(header, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Text(shown_note, size=11 if not wrap else 10, color=MUTED),
    ]
    if chips:
        # صف واحد يتمرر أفقياً: البطاقة تنمو مع كل سطر، وسطران من الصور
        # يدفعان أزرار الحذف والنقل خارج الشاشة القصيرة.
        lines.append(
            ft.Row(chips, wrap=True, spacing=8, run_spacing=8)
            if wrap
            else ft.Row(chips, spacing=8, height=52, scroll=ft.ScrollMode.AUTO)
        )
    return lines
