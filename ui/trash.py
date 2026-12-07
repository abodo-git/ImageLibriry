"""السلة: الاسترجاع، الحذف النهائي، والإفراغ."""

from __future__ import annotations

import flet as ft

from core import (
    Entry,
    photo_count,
)
from ui.base import ScreenBase, failed_name
from ui.labels import photo_verb
from ui.theme import (
    DANGER,
    MUTED,
    TEXT,
)


class TrashScreen(ScreenBase):
    """السلة: الاسترجاع، الحذف النهائي، والإفراغ."""

    def _undo_trash(self, entry: Entry) -> None:
        try:
            restored = self.library.restore_from_trash(entry)
        except ValueError as exc:
            self._error(str(exc))
            return
        self.show_library()
        self._toast(f"تمت استعادة «{restored.name}»")

    def _trash_dialog(self) -> None:
        entries = self.library.trashed_entries()
        rows: list[ft.Control] = []
        for entry in entries:
            rows.append(
                ft.Row(
                    [
                        ft.Text(entry.name, size=12, color=TEXT, expand=True),
                        ft.TextButton(
                            "استعادة",
                            on_click=lambda _e, item=entry: self._restore_from_trash_dialog(item),
                        ),
                        ft.TextButton(
                            "حذف نهائي",
                            on_click=lambda _event, item=entry: self._purge_from_trash_dialog(item),
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )
            )
        if not rows:
            # سلة فارغة بلا كلمة عن كيف تصل الصور إليها تترك المستخدم يبحث
            rows.append(
                ft.Text(
                    "السلة فارغة. ما تحذفه من المكتبة يصل إلى هنا، ويبقى قابلاً"
                    " للاستعادة حتى تفرّغها.",
                    size=12,
                    color=MUTED,
                )
            )

        def confirm_empty(_event) -> None:
            self.page.pop_dialog()
            bar, count, name, stop = self.progress_dialog("حذف نهائي", len(entries))
            progress = self.progress_reporter(bar, count, name)

            def finish(report) -> None:
                self.page.pop_dialog()
                self.show_library()
                if report.cancelled:
                    self._toast(
                        f"أُوقف تفريغ السلة بعد {photo_count(report.deleted)}"
                        f" من {photo_count(report.planned)}، والباقي في السلة"
                    )
                elif report.failed:
                    self._error(
                        f"{photo_verb('حُذف')} نهائياً {photo_count(report.deleted)}،"
                        f" و{photo_verb('تعذّر')} {photo_count(report.failed)}:"
                        f" {failed_name(report)}"
                        f" — {report.failure}"
                    )
                else:
                    self._toast(f"{photo_verb('حُذف')} نهائياً: {photo_count(report.deleted)}")

            def work() -> None:
                report = self.library.empty_trash(
                    progress=progress, should_stop=stop.is_set
                )
                # الإغلاق والرسالة على خيط الواجهة: من خيط العمل لا يصلان
                self.on_ui_thread(lambda: finish(report))

            runner = getattr(self.page, "run_thread", None)
            if runner is None:  # صفحة اختبار بلا خيوط
                work()
            else:
                runner(work)

        def cancel_empty(_event) -> None:
            self.page.pop_dialog()
            self._trash_dialog()

        def ask_empty(_event) -> None:
            """الإفراغ هو الفعل الوحيد الذي لا رجعة فيه، فيُسأل عنه مرة ثانية."""
            if not entries:
                return
            self.page.pop_dialog()
            self.page.show_dialog(
                ft.AlertDialog(
                    modal=True,
                    title=ft.Text("حذف نهائي"),
                    content=ft.Text(
                        f"ستُحذف نهائياً: {photo_count(len(entries))}، ولا يمكن التراجع. "
                        "هل تريد المتابعة؟",
                        size=12,
                        color=MUTED,
                    ),
                    actions=[
                        ft.TextButton("إلغاء", on_click=cancel_empty),
                        ft.FilledButton(
                            f"حذف نهائياً ({len(entries)})",
                            on_click=confirm_empty,
                            style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                        ),
                    ],
                    actions_alignment=ft.MainAxisAlignment.END,
                )
            )

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(f"السلة ({len(entries)})"),
                content=ft.Container(
                    width=520,
                    content=ft.Column(
                        [
                            ft.Text(
                                "الصور هنا خارج المكتبة ولم تُحذف من القرص بعد.",
                                size=11,
                                color=MUTED,
                            ),
                            ft.ListView(controls=rows, height=320, spacing=4),
                        ],
                        tight=True,
                        spacing=10,
                    ),
                ),
                actions=[
                    ft.TextButton("إغلاق", on_click=lambda _event: self.page.pop_dialog()),
                    ft.FilledButton(
                        f"إفراغ السلة ({len(entries)})",
                        on_click=ask_empty,
                        style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                    ),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _restore_from_trash_dialog(self, entry: Entry) -> None:
        self.page.pop_dialog()
        self._undo_trash(entry)
        self._trash_dialog()

    def _purge_from_trash_dialog(self, entry: Entry) -> None:
        self.page.pop_dialog()
        self.library.purge(entry)
        self.library.mark_destructive_seen()
        self.show_library()
        self._toast(f"حُذفت نهائياً: «{entry.name}»")
        self._trash_dialog()
