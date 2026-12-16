"""السلة: الاسترجاع، الحذف النهائي، والإفراغ."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import flet as ft

from core import (
    Entry,
    isolate_ltr,
    photo_count,
)
from ui.base import ScreenBase, failed_name, failure_text, photo_label
from ui.labels import photo_verb
from ui.theme import (
    DANGER,
    MUTED,
    TEXT,
)


class TrashScreen(ScreenBase):
    """السلة: الاسترجاع، الحذف النهائي، والإفراغ."""

    def _apply_restore(self, entry: Entry) -> bool:
        """يعيد صورة من السلة ويقول ما جرى، ولا يقول «استُعيدت» قبل أن تقع.

        كان يمسك ``ValueError`` وحده، و``restore_from_trash`` ينقل ملفاً قد
        يفشل بـ``OSError`` (قرص ممتلئ، أو ملف مقفول، أو مجلد بلا صلاحية)، فيخرج
        الاستثناء إلى سطر لا يقرأه أحد ويبقى الملف في السلة بلا كلمة. والاستعادة
        هي ما يفعله من فقد شيئاً أصلاً، فصمتها أسوأ من رسالة فشل: يظنّ أنه
        استعاد، ثم لا يجد الصورة في المكتبة ولا يعرف لماذا.
        """
        # الاسم على القرص قد يتغيّر إن كان مشغولاً، والاسم المعروض لا:
        # فتُقارن المسارات ويُقال الجديد. رسالة تقول الاسم المحفوظ عن ملف
        # اسمه غيره تجعل بطاقتين متطابقتين التسمية وهما ملفان.
        # الاسم الأصلي يُقرأ من مسار السلة: مفتاح الصفّ هناك، فمقارنة
        # المسار بعد الاستعادة كانت تقول «كان مشغولاً» في كل استعادة.
        # القراءة قبل الاستعادة محروسة معها، والالتقاط بالثلاثة: كان يمسك
        # ``OSError`` و``ValueError`` ويسقط ``sqlite3.Error``، ففهرس مقفل يخرج
        # من معالج «تراجع» بلا كلمة — قيس (09:22) في الموضعين: قراءة
        # ``data_rel_path`` والكتابة ``restore_from_trash``.
        try:
            before = self.library.data_rel_path(entry.rel_path)
            # مجلد التصنيف قد يكون ذهب من القرص (حذفه المستخدم من خارج
            # البرنامج)، والاستعادة تُعيد إنشاءه. فمن حذف تصنيفاً يجد مجلده
            # عاد بلا كلمة — قيس (11:54): ``category_dir_back=True``.
            category = Path(before).parent
            category_was_gone = (
                str(category) not in ("", ".")
                and not (self.library.data_dir / category).is_dir()
            )
            restored = self.library.restore_from_trash(entry)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("استعادة الصورة", exc, photo_label(entry)))
            return False
        self.show_library()
        said = f"تمت استعادة «{restored.name}»"
        if restored.rel_path != before:
            said += (
                f" باسم {isolate_ltr(Path(restored.rel_path).name)}"
                " لأن الاسم كان مشغولاً"
            )
        if category_was_gone:
            said += (
                f"، وأُعيد مجلد التصنيف «{category}» لأنه كان قد ذهب من القرص"
                " — احذفه من جديد إن كنت تريده محذوفاً"
            )
        self._toast(said)
        return True

    def _undo_trash(self, entry: Entry) -> None:
        """التراجع بعد الحذف: الباب نفسه، حتى لا يصمت مسار ويقول آخر."""
        self._apply_restore(entry)

    def _apply_purge(self, entry: Entry) -> bool:
        """حذف نهائي من السلة: لا رجعة فيه، فلا يُعلن قبل أن يقع."""
        try:
            self.library.purge(entry)
        except Exception as exc:
            self._error(failure_text("الحذف النهائي", exc, photo_label(entry)))
            return False
        self.library.mark_destructive_seen()
        self.show_library()
        self._toast(f"حُذفت نهائياً: «{entry.name}»")
        return True

    def _photos_left_in_trash(self) -> int | None:
        """كم صورة في السلة الآن، أو ``None`` إن تعذّر عدّها.

        ``None`` لا يعني صفراً: يعني أن العدّ لم يقع، فلا يُبنى عليه رقم.
        """
        with contextlib.suppress(Exception):
            return len(self.library.trashed_entries())
        return None

    def _empty_trash_result(self, report) -> str:
        """سطر واحد لتفريغ السلة: حُذف كم، وتعذّر كم، وما بقي في السلة الآن.

        كان للمسارين شكلان: الإيقاف يقول «والباقي في السلة» بلا عدد، والفشل
        يقول «تعذّر 2: «اسم» — سبب» ولا يقول إن الاثنتين ما زالتا في السلة، ولا
        أن الإفراغ الثاني يكملهما. ومن قرأ «حُذف 3 وتعذّر 2» لا يعرف أين ذهبت
        الاثنتان، فيحسبها ذهبت مع الثلاث.
        """
        parts: list[str] = []
        if report.cancelled:
            head = f"أُوقف تفريغ السلة بعد {photo_count(report.deleted, accusative=True)}"
            if report.planned and report.deleted < report.planned:
                head += f" من {photo_count(report.planned, accusative=True)}"
            parts.append(head)
        else:
            parts.append(f"{photo_verb('حُذف')} نهائياً: {photo_count(report.deleted)}")
        if report.failed:
            first = f": «{failed_name(report)}»" if report.failure_name else ""
            reason = f" — {report.failure}" if report.failure else ""
            parts.append(f"{photo_verb('تعذّر')} {photo_count(report.failed)}{first}{reason}")
        left = self._photos_left_in_trash()
        if left:
            # العدد مقروء من السلة الآن لا من عدّاد في الذاكرة: الرقم يصف
            # المكان الذي يُسمّيه. وإن تعذّر قراءته لا يُقال رقم أصلاً.
            parts.append(f"والباقي في السلة: {photo_count(left)}، وأعد الإفراغ ليكمل")
        return "، ".join(parts)

    def _trash_dialog(self) -> None:
        """يفتح السلة، ويقول سبب تعذّر ذلك بدل زرّ لا يفعل شيئاً.

        الحوار يقرأ الفهرس في ثلاثة مواضع (``trashed_entries``، ``trash_state``،
        ``data_rel_path``)، وأي فشل قراءة كان يخرج من المعالج ولا يفتح شيئاً ولا
        يقول لماذا — قيس (08:31) على ``trash_state``: الاستثناء خرج، ولم تُقل
        كلمة، فالنقر على «السلة» لا يقع له أثر.
        """
        try:
            self._show_trash_dialog()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(failure_text("فتح السلة", exc))

    def _show_trash_dialog(self) -> None:
        """جسم الحوار: ``_trash_dialog`` هو الباب المحروس عليه."""
        entries = self.library.trashed_entries()
        # ما في السلة يُقاس على القرص: صفٌّ بقي وملفه ذهب من خارج البرنامج
        # كان يُعرض بجانب زرّ «استعادة» لا يفعل شيئاً غير «ملف السلة غير موجود»،
        # وتحت سطر يقول إن صور السلة «لم تُحذف من القرص بعد» — وهو كذب عن تلك
        # الصورة. يُقرأ العدد من القرص عند كل فتح، لا من عدّاد في الذاكرة.
        state = self.library.trash_state()
        lost = set(state.lost)
        rows: list[ft.Control] = []
        for entry in entries:
            restore: ft.Control = (
                ft.Text("ملفها غير موجود على القرص", size=11, color=DANGER)
                if self.library.data_rel_path(entry.rel_path) in lost
                else ft.TextButton(
                    "استعادة",
                    on_click=lambda _e, item=entry: self._restore_from_trash_dialog(item),
                )
            )
            rows.append(
                ft.Row(
                    [
                        ft.Text(entry.name, size=12, color=TEXT, expand=True),
                        restore,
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
            # نقرة ثانية على الزرّ نفسه (نقر مزدوج) تجد السلة قد فرغت: لا
            # يُقال «حُذف نهائياً: لا صور» عن فعل وقع مرة واحدة.
            try:
                still_there = self.library.trashed_entries()
            except (OSError, ValueError, sqlite3.Error) as exc:
                # قيس (14:53): القراءة كانت بلا حارس، فالنقرة الثانية لا تقول
                # شيئاً إن كان الفهرس مشغولاً.
                self._error(failure_text("تفريغ السلة", exc))
                return
            if not still_there:
                return
            self.close_dialog()
            bar, count, name, stop = self.progress_dialog("حذف نهائي", len(entries))
            progress = self.progress_reporter(bar, count, name, stop)

            def finish(report) -> None:
                self.close_progress_dialog()
                self.show_library()
                said = self._empty_trash_result(report)
                # الفشل يبقى بلون الخطأ، والنجاح عابراً — والسطر واحد في الحالين.
                if report.failed:
                    self._error(said)
                else:
                    self._toast(said)

            def work() -> None:
                try:
                    report = self.library.empty_trash(
                        progress=progress, should_stop=stop.is_set
                    )
                except Exception as exc:  # noqa: BLE001 - يُقال السبب ولا يبقى الحوار مفتوحاً
                    message = failure_text("تفريغ السلة", exc)
                    self.on_ui_thread(lambda: self._abort_progress(message))
                    return
                # الإغلاق والرسالة على خيط الواجهة: من خيط العمل لا يصلان
                self.on_ui_thread(lambda: finish(report))

            runner = getattr(self.page, "run_thread", None)
            if runner is None:  # صفحة اختبار بلا خيوط
                work()
            else:
                runner(work)

        def cancel_empty(_event) -> None:
            self.close_dialog()
            self._trash_dialog()

        def ask_empty(_event) -> None:
            """الإفراغ هو الفعل الوحيد الذي لا رجعة فيه، فيُسأل عنه مرة ثانية."""
            if not entries:
                # قيس (06:35) بجرد الأزرار: زرّ «إفراغ السلة (0)» يُضغط فلا
                # يقع شيء ولا يُقال شيء. زرّ معروض لا بد أن يقول لماذا لم
                # يفعل، وإلا بدا معطلاً.
                self._toast("السلة فارغة، لا شيء ليُحذف")
                return
            self.close_dialog()
            self.open_dialog(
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

        # سطر المقدمة يصف ما في السلة، فلا يُقال عن سلة فارغة: قيس (06:35) أن
        # الحوار الفارغ كان يقول «السلة فارغة…» ثم «الصور هنا خارج المكتبة
        # ولم تُحذف من القرص بعد» — جملتان تتناقضان في نافذة واحدة.
        intro = (
            []
            if not entries
            else [
                ft.Text(
                    self._trash_intro(state),
                    size=11,
                    color=MUTED,
                )
            ]
        )
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(f"السلة ({len(entries)})"),
                content=ft.Container(
                    width=520,
                    content=ft.Column(
                        [
                            *intro,
                            ft.ListView(controls=rows, height=320, spacing=4),
                        ],
                        tight=True,
                        spacing=10,
                    ),
                ),
                actions=[
                    ft.TextButton("إغلاق", on_click=lambda _event: self.close_dialog()),
                    ft.FilledButton(
                        f"إفراغ السلة ({len(entries)})",
                        on_click=ask_empty,
                        style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                    ),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _trash_intro(self, state) -> str:
        """سطر السلة الأول: يقول ما في السلة فعلاً، ومنها ما ذهب ملفه.

        السطر كان واحداً في كل حال: «الصور هنا خارج المكتبة ولم تُحذف من القرص
        بعد». وهو صحيح في الحالة العادية، وكذب على صورة حُذف ملفها من خارج
        البرنامج: صفّها في السلة وملفها ليس على القرص.
        """
        if not state.lost:
            return "الصور هنا خارج المكتبة ولم تُحذف من القرص بعد."
        return (
            f"الصور هنا خارج المكتبة، إلا {photo_count(len(state.lost))}"
            f" ذهب ملفها من القرص فلا تُستعاد، أوّلها «{state.lost[0]}»."
            " حذفها النهائي يزيل صفّها من الفهرس."
        )

    def _restore_from_trash_dialog(self, entry: Entry) -> None:
        self.close_dialog()
        self._undo_trash(entry)
        self._trash_dialog()

    def _purge_from_trash_dialog(self, entry: Entry) -> None:
        """حذف نهائي لصورة واحدة: يُسأل عنه كما يُسأل عن إفراغ السلة كلها.

        الفعل الوحيد الذي لا رجعة فيه كان يُقع بنقرة واحدة من صفّ السلة، بينما
        إفراغ السلة كلها يُسأل عنه مرتين. الزرّ الأصغر كان أقلّ سؤالاً من
        الأكبر، والحذف فيه كالحذف فيه. والسؤال يسمّي الصورة في نصّه: تأكيد لا
        يحمل الاسم يُقرأ «حذف نهائي» على أيّ صورة كانت.
        """
        self.close_dialog()
        self.open_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("حذف نهائي"),
                content=ft.Text(
                    f"ستُحذف نهائياً: «{entry.name}»"
                    f" ({isolate_ltr(Path(entry.rel_path).name)})،"
                    " ولا يمكن التراجع. هل تريد المتابعة؟",
                    size=12,
                    color=MUTED,
                ),
                actions=[
                    ft.TextButton(
                        "إلغاء", on_click=lambda _event: self._cancel_purge()
                    ),
                    ft.FilledButton(
                        "حذف نهائياً",
                        on_click=lambda _event: self._confirm_purge(entry),
                        style=ft.ButtonStyle(bgcolor=DANGER, color="#FFFFFF"),
                    ),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
        )

    def _cancel_purge(self) -> None:
        self.close_dialog()
        self._trash_dialog()

    def _in_trash(self, entry: Entry) -> bool:
        """هل الصفّ ما زال في السلة؟ يُسأل قبل كل تنفيذ، لا بعده."""
        return any(
            item.rel_path == entry.rel_path
            for item in self.library.trashed_entries()
        )

    def _confirm_purge(self, entry: Entry) -> None:
        """الحذف بعد السؤال، ثم العودة إلى السلة؛ وفشله يبقى على الشاشة.

        ونقرة ثانية على الزرّ نفسه تجد الصورة قد حُذفت: لا تُنفَّذ ثانياً، ولا
        يُقال «حُذفت» مرتين، ولا تُغلق السلة التي أُعيد فتحها. سؤال واحد يعني
        تنفيذاً واحداً.
        """
        if not self._in_trash(entry):
            return
        self.close_dialog()
        if self._apply_purge(entry):
            self._trash_dialog()
        self._trash_dialog()
