"""التحقق الكامل من مجموعات التكرار، في الخلفية.

البصمة الجزئية تجمع الصور، والبصمة الكاملة وحدها تسمح بالحذف. قراءة الملفات
كلها عملية ثقيلة، فلا تجري على خيط الواجهة، ولا تبدأ من نفسها: تُطلب صراحةً
عند فتح مراجعة التكرارات فقط، وتُبلّغ عن تقدّمها.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable

from core import GroupVerdict, Library, run_batch

Result = GroupVerdict


class DedupeScanner:
    """يفحص مجموعات التكرار واحدة بعد أخرى في خيط واحد خلفي."""

    def __init__(
        self,
        library: Library,
        on_progress: Callable[[int, int], None] | None = None,
        on_done: Callable[[dict[tuple[str, ...], Result]], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        self.library = library
        self.on_progress = on_progress
        self.on_done = on_done
        self.results: dict[tuple[str, ...], Result] = {}
        self.total = 0
        self.done = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # يطلبه زر الإيقاف في الواجهة، فتُترك المجموعات الباقية بلا فحص
        self.should_stop = should_stop
        self.stopped = False

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, groups: list[list[str]]) -> None:
        self.stop()
        self.results = {}
        self.total = len(groups)
        self.done = 0
        self.stopped = False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(groups,), name="dedupe-scan", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _verify_one(self, group: list[str]) -> None:
        """يتحقق من مجموعة واحدة ويكتب حكمها في ``results``."""
        self.results[tuple(group)] = self.library.verify_duplicate_group(list(group))

    def _run(self, groups: list[list[str]]) -> None:
        try:
            for group in groups:
                if self._stop.is_set() or (
                    self.should_stop is not None and self.should_stop()
                ):
                    self.stopped = True
                    break
                key = tuple(group)
                # العقد في ``run_batch``: مجموعة تُقرأ فيفشل قراءتها لا تُسقط
                # المسح كله، وتُحكم عليها بأن صورها لم تُقرأ.
                run = run_batch([group], self._verify_one)
                for _failure in run.failures:
                    self.results[key] = GroupVerdict(ok=False, unreadable=list(group))
                self.done += 1
                if self.on_progress is not None:
                    # تقدّم المسح تحسين: الواجهة قد تكون أُغلقت، والمسح يكمل
                    # لأن نتيجته تُكتب في الفهرس لا في الشاشة.
                    with contextlib.suppress(Exception):
                        self.on_progress(self.done, self.total)
        finally:
            self.library.close_thread_connection()
        if self.on_done is not None:
            # تسليم النتائج: لو أُغلقت الواجهة فلا مستقبل، والنتائج في
            # ``self.results`` لمن يقرأها.
            with contextlib.suppress(Exception):
                self.on_done(self.results)
