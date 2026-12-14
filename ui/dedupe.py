"""مراجعة التكرارات: تحقق كامل في الخلفية، ثم قرار واحد بعدد معروف.

البصمة الجزئية تجمع الصور، والبصمة الكاملة وحدها تسمح بالنقل. الفحص يجري في
خيط خلفي عند الطلب فقط، ولا يبدأ من نفسه عند فتح المكتبة.
"""

from __future__ import annotations

import contextlib
from typing import Any

import flet as ft

from core import (
    GroupRefused,
    format_date_ltr,
    group_count,
    photo_count,
    progress_count,
    run_batch,
)
from hashing import DedupeScanner
from ui.base import ScreenBase
from ui.labels import photo_verb, verb_for
from ui.theme import BORDER, CARD, DANGER, MUTED, TEXT


class DedupeScreen(ScreenBase):
    """يفحص المجموعات التي رصدتها البصمة، ويعرض ما سيُنقل قبل أن يُنقل."""

    dedupe_scanner: Any

    def _finish_move(
        self, moved: int, refused: list[str], done: int, total_groups: int
    ) -> None:
        """يقول ما نُقل، أو أين توقّف وما تُرك، أو أي صورة رُفضت ولماذا."""
        self.close_progress_dialog()
        self.show_library()
        if done < total_groups:
            tail = (
                f"و{photo_verb('نُقل')} {photo_count(moved)} إلى السلة. الباقي لم يُمسّ؛"
                if moved
                else "ولم يُنقل شيء. الباقي لم يُمسّ؛"
            )
            self._toast(
                f"أُوقف النقل بعد {progress_count(done, total_groups)}،"
                f" {tail} أعد التحقق لإكماله"
            )
            return
        if refused:
            shown = "؛ ".join(refused[:3])
            if len(refused) > 3:
                shown += f"؛ و{group_count(len(refused) - 3)} غيرها"
            self._error(
                f"{photo_verb('نُقل')} إلى السلة: {photo_count(moved)}،"
                f" و{verb_for('group', 'تعذّر')} {group_count(len(refused))}: {shown}"
            )
        else:
            self._toast(f"{photo_verb('نُقل')} إلى السلة: {photo_count(moved)}")

    def _dedupe_scan(self) -> None:
        groups = self.library.duplicate_groups_live_paths()
        if not groups:
            # الرسالة تقول كيف تُكوَّن المجموعة، لا أنها غائبة فقط
            self._toast(
                "لا توجد مجموعات تكرار مسجّلة. «ربط كتكرار» من شاشة التفاصيل"
                " هو ما يكوّنها"
            )
            return

        bar, count, name, stop = self.progress_dialog(
            "التحقق من التكرار", len(groups)
        )
        name.value = "تُقرأ كل صورة بكاملها للتحقق، وقد يطول ذلك في المكتبات الكبيرة"

        def on_progress(done: int, total: int) -> None:
            def draw() -> None:
                if stop.is_set():
                    return  # سطر الإيقاف يبقى كما كتبه ``stop_progress``
                bar.value = (done / total) if total else None
                count.value = progress_count(done, total)
                # رسم الشريط تحسين: النافذة قد تكون أُغلقت، والمسح يكمل لأن
                # نتيجته تُكتب في الفهرس لا في الشاشة.
                with contextlib.suppress(Exception):
                    self.page.update()

            self.on_ui_thread(draw)

        def on_done(results) -> None:
            self.on_ui_thread(lambda: finish(results))

        def finish(results) -> None:
            # الحوار قد يكون أُغلق (إلغاء) قبل وصول النتائج: إغلاقه مرة أخرى
            # ليس شرطاً لعرضها.
            with contextlib.suppress(Exception):
                self.close_progress_dialog()
            scanner = self.dedupe_scanner
            if stop.is_set() or (scanner is not None and scanner.stopped):
                # نتائج ناقصة لا تُعرض كمراجعة: من يوقف لا يُسأل عن نقل
                self._toast(
                    f"أُوقف التحقق بعد {progress_count(len(results), len(groups))}،"
                    " ولم يُنقل شيء. أعد التحقق لإكمال الباقي"
                )
                return
            self._show_dedupe_review(results)

        self.dedupe_scanner = DedupeScanner(
            self.library,
            on_progress=on_progress,
            on_done=on_done,
            should_stop=stop.is_set,
        )
        self.dedupe_scanner.start(groups)

    def _keeper_line(self, keeper: str) -> str:
        entry = self.library.entries.get(keeper)
        if entry is None:
            return keeper
        shown = format_date_ltr(entry.date, entry.time_known)
        return f"تُحفظ: {entry.name} — الأقدم تاريخاً ({shown})"

    def _name_of(self, rel_path: str) -> str:
        entry = self.library.entries.get(rel_path)
        return entry.name if entry is not None else rel_path

    def _names(self, paths: list[str]) -> str:
        shown = [f"«{self._name_of(path)}»" for path in paths[:3]]
        if len(paths) > 3:
            shown.append(f"و{photo_count(len(paths) - 3)} غيرها")
        return "، ".join(shown)

    def _refused_text(self, refused: GroupRefused) -> str:
        """لماذا رُفضت مجموعة: صور لم تُقرأ، أو بصمة اختلفت."""
        verdict = refused.verdict
        if verdict.unreadable:
            return f"لم تُقرأ {self._names(verdict.unreadable)}"
        if verdict.differing:
            return f"بصمتها تختلف: {self._names(verdict.differing)}"
        return str(refused)

    def _show_dedupe_review(self, results) -> None:
        verified = [group for group, verdict in results.items() if verdict.ok]
        refused = [
            (group, verdict) for group, verdict in results.items() if not verdict.ok
        ]
        unreadable = [path for _group, verdict in refused for path in verdict.unreadable]

        if not verified:
            if unreadable:
                # "لا نسخ متطابقة" كذب إن كانت هناك صور لم تُقرأ أصلاً
                title = "لم يكتمل التحقق"
                body = (
                    f"تعذّرت قراءة {photo_count(len(unreadable))}:"
                    f" {self._names(unreadable)}. فلا يمكن الحكم عليها، ولم يُنقل شيء."
                    " أعد التحقق بعد إصلاحها."
                )
            else:
                title = "لا نسخ متطابقة"
                body = (
                    "جُمعت الصور بالبصمة الجزئية، لكن البصمة الكاملة لم تتطابق،"
                    " فلم يُنقل شيء."
                )
            self.page.show_dialog(
                ft.AlertDialog(
                    modal=True,
                    title=ft.Text(title),
                    content=ft.Text(
                        body,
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

        for _group, verdict in refused:
            if verdict.unreadable:
                line = (
                    f"لم تُقرأ: {self._names(verdict.unreadable)}،"
                    " فلا حكم عليها ولم يُنقل منها شيء"
                )
            else:
                line = (
                    f"بصمتها تختلف: {self._names(verdict.differing)}،"
                    " فلم يُنقل منها شيء"
                )
            rows.append(ft.Text(line, size=11, color=DANGER))

        def confirm(_event) -> None:
            self.page.pop_dialog()
            total_groups = len(verified)
            bar, count, name, stop = self.progress_dialog(
                "نقل النسخ المكررة", total_groups
            )
            name.value = "تُقرأ كل صورة كاملة مرة أخرى قبل نقلها"

            def progress(done: int, label: str) -> None:
                def draw() -> None:
                    if stop.is_set():
                        return  # كما في شريط المسح: سطر الإيقاف لا يُمحى
                    bar.value = (done / total_groups) if total_groups else None
                    count.value = progress_count(done, total_groups)
                    name.value = label
                    name.tooltip = label or None
                    # كما في شريط المسح الأول: الرسم تحسين والنتيجة في الفهرس.
                    with contextlib.suppress(Exception):
                        self.page.update()

                self.on_ui_thread(draw)

            def work() -> None:
                moved = 0
                refused: list[str] = []
                done = 0
                for group in verified:
                    if stop.is_set():
                        break
                    keeper = keepers[group]
                    progress(done, self._name_of(keeper))
                    counted: list[int] = []

                    def move_one(
                        item: tuple[str, ...],
                        keeper: str = keeper,
                        counted: list[int] = counted,
                    ) -> None:
                        counted.append(self.library.dedupe_group(list(item), keeper))

                    # العقد في ``run_batch``: مجموعة رفضت أو تعذّرت لا تُسقط
                    # بقية المجموعات، وتُسمّى وتُقال في نهاية الشاشة.
                    run = run_batch([group], move_one)
                    moved += sum(counted)
                    for failure in run.failures:
                        if isinstance(failure.error, GroupRefused):
                            # مجموعة رفضت الآن ما قُبل قبل قليل: تُسمّى وتُقال
                            refused.append(self._refused_text(failure.error))
                        else:
                            refused.append(failure.reason)
                    done += 1
                    progress(done, self._name_of(keeper))
                self.on_ui_thread(
                    lambda: self._finish_move(moved, refused, done, total_groups)
                )

            runner = getattr(self.page, "run_thread", None)
            if runner is None:  # صفحة اختبار بلا خيوط
                work()
            else:
                runner(work)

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
