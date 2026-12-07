"""مراجعة التكرارات: تحقق كامل في الخلفية، ثم قرار واحد بعدد معروف.

البصمة الجزئية تجمع الصور، والبصمة الكاملة وحدها تسمح بالنقل. الفحص يجري في
خيط خلفي عند الطلب فقط، ولا يبدأ من نفسه عند فتح المكتبة.
"""

from __future__ import annotations

import contextlib
from typing import Any

import flet as ft

from core import format_date_ltr, group_count, photo_count, progress_count
from hashing import DedupeScanner
from ui.base import ScreenBase
from ui.theme import BORDER, CARD, DANGER, MUTED, TEXT


class DedupeScreen(ScreenBase):
    """يفحص المجموعات التي رصدتها البصمة، ويعرض ما سيُنقل قبل أن يُنقل."""

    dedupe_scanner: Any

    def _dedupe_scan(self) -> None:
        groups = self.library.duplicate_groups_live_paths()
        if not groups:
            self._toast("لا توجد مجموعات تكرار مسجّلة")
            return

        progress = ft.Text(f"جارٍ التحقق من {group_count(len(groups))}…", size=12, color=MUTED)
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("التحقق من التكرار"),
                content=progress,
            )
        )

        def on_progress(done: int, total: int) -> None:
            progress.value = f"تحقّق {progress_count(done, total)}…"
            with contextlib.suppress(Exception):
                self.page.update()

        def on_done(results) -> None:
            with contextlib.suppress(Exception):
                self.page.pop_dialog()
            self._show_dedupe_review(results)

        self.dedupe_scanner = DedupeScanner(self.library, on_progress=on_progress, on_done=on_done)
        self.dedupe_scanner.start(groups)

    def _keeper_line(self, keeper: str) -> str:
        entry = self.library.entries.get(keeper)
        if entry is None:
            return keeper
        shown = format_date_ltr(entry.date, entry.time_known)
        return f"تُحفظ: {entry.name} — الأقدم تاريخاً ({shown})"

    def _show_dedupe_review(self, results) -> None:
        verified = [group for group, (ok, _problems) in results.items() if ok]
        refused = [group for group, (ok, _problems) in results.items() if not ok]

        if not verified:
            self.page.show_dialog(
                ft.AlertDialog(
                    modal=True,
                    title=ft.Text("لا نسخ متطابقة"),
                    content=ft.Text(
                        "جُمعت الصور بالبصمة الجزئية، لكن البصمة الكاملة لم تتطابق، فلم يُنقل شيء.",
                        size=12,
                        color=MUTED,
                    ),
                    actions=[
                        ft.TextButton("إغلاق", on_click=lambda _event: self.page.pop_dialog())
                    ],
                )
            )
            return

        rows: list[ft.Control] = []
        total = 0
        keepers: dict[tuple[str, ...], str] = {}
        for group in verified:
            paths = list(group)
            keeper = self.library.keeper_for(paths)
            keepers[group] = keeper
            copies = len(paths) - 1
            total += copies
            rows.append(
                ft.Container(
                    bgcolor=CARD,
                    border=ft.Border.all(1, BORDER),
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                    content=ft.Column(
                        [
                            ft.Text(self._keeper_line(keeper), size=12, color=TEXT),
                            ft.Text(
                                f"ونسخ أخرى متطابقة معها: {copies}",
                                size=11,
                                color=MUTED,
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                )
            )

        if refused:
            rows.append(
                ft.Text(
                    "مجموعات لم تتطابق بصمتها الكاملة، ولن يُنقل منها شيء: "
                    f"{group_count(len(refused))}",
                    size=11,
                    color=DANGER,
                )
            )

        def confirm(_event) -> None:
            self.page.pop_dialog()
            moved = 0
            for group in verified:
                try:
                    moved += self.library.dedupe_group(list(group), keepers[group])
                except ValueError:
                    continue
            self.show_library()
            self._toast(f"نُقل إلى السلة: {photo_count(moved)}")

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(f"نسخ متطابقة ({group_count(len(verified))})"),
                content=ft.Container(
                    width=560,
                    content=ft.Column(
                        [
                            ft.Text(
                                "لا يُنقل شيء قبل أن تتطابق البصمة الكاملة لكل صورة "
                                "في المجموعة. ما يُنقل يذهب إلى السلة ويمكن استرجاعه.",
                                size=11,
                                color=MUTED,
                            ),
                            ft.ListView(controls=rows, height=320, spacing=8),
                        ],
                        tight=True,
                        spacing=10,
                    ),
                ),
                actions=[
                    ft.TextButton("إلغاء", on_click=lambda _event: self.page.pop_dialog()),
                    ft.FilledButton(
                        f"نقل الملفات المحددة ({total}) إلى السلة",
                        on_click=confirm,
                        style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                    ),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )
