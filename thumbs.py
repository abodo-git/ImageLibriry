"""عامل صنع المصغرات: أولوية للصفحة المعروضة، والباقي في الخلفية.

القاعدة التي يقوم عليها: الصفحة التي ينظر إليها المستخدم تُخدم أولاً، ثم
يكمل العامل بقية المكتبة. لو خُدمت المكتبة بالترتيب فقط لرأى المستخدم شاشة
بلا مصغرات لساعات، ولو خُدمت الصفحة فقط لتوقف كل تمرير جديد على الانتظار.

التقدّم محفوظ في الفهرس نفسه: الصورة تخرج من قائمة العمل بمجرد أن تصير لها
مصغرة، والصورة التي تفشل تُسجّل في ``thumb_failures`` فلا تُعاد محاولتها في
كل دفعة. لا يوجد مؤشر منفصل يمكن أن يفسد أو يبدأ من جديد بعد إعادة التشغيل.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections import deque
from collections.abc import Callable

from core import (
    Entry,
    Library,
    ThumbNotMade,
    TransientRetry,
    failure_record,
    run_batch,
)


class ThumbWorker:
    """خيط واحد يصنع المصغرات بالترتيب الذي يطلبه التطبيق."""

    def __init__(
        self,
        library: Library,
        on_ready: Callable[[Entry], None] | None = None,
        entry_for: Callable[[str], Entry | None] | None = None,
        batch: int = 50,
        on_failed: Callable[[str, str, BaseException | None], None] | None = None,
    ) -> None:
        self.library = library
        self.on_ready = on_ready
        self.on_failed = on_failed
        self.entry_for = entry_for or (lambda rel: library.entries.get(rel))
        self.batch = batch
        # فشل عابر (قفل فهرس) يُعاد بعد مهلة، لا فوراً: الإعادة الفورية قاست
        # 75,793 محاولة في 1.5 ثانية على صورة واحدة، تُحرق نواة وتزحم الخيط
        # الوحيد الذي يخدم مصغرات المكتبة كلها. والقرار وجدوله في كائن واحد
        # (``TransientRetry``) يقرأه موضع آخر أيضاً.
        self.retry = TransientRetry()

        self._queue: deque[str] = deque()
        self._queued: set[str] = set()
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.made = 0
        self.failed = 0
        # المصغرة الكاملة تُصنع فقط حين يعرض التطبيق الصور بنسبتها: وضع
        # «مقصوص» لا يحتاجها، وصنعها له يكلّف قرصاً بلا فائدة.
        self.fit_wanted = False

    # -- الواجهة ----------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="thumb-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._event.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def request(self, entry: Entry) -> None:
        """يطلب مصغرة لصورة معروضة الآن: تتقدّم على كل ما في الطابور."""
        needs_fit = self.fit_wanted and self.library.fit_thumbnail(entry) is None
        if entry.has_thumbnail and entry.card_path is not None and not needs_fit:
            return
        with self._lock:
            if entry.rel_path in self._queued:
                return
            self._queued.add(entry.rel_path)
            self._queue.appendleft(entry.rel_path)
        self.start()
        self._event.set()

    def retry_failed(self) -> int:
        """يمسح سجل الفشل ويعيد فحص تلك الصور من جديد.

        الإعادة تكرار صادق: صورة تالفة تفشل مرة أخرى ويُقال ذلك، وصورة فشلت
        لسبب عابر (ملف مقفول، ذاكرة ممتلئة) تنجح.
        """
        cleared = self.library.clear_thumb_failures()
        self.start()
        self._event.set()
        return cleared

    def _report_failure(
        self, rel_path: str, error: BaseException | None, note: str = ""
    ) -> bool:
        """يسجّل الفشل ويبلّغ الواجهة، فلا تبقى صورة فاشلة بلا سبب ظاهر.

        استثناء واحد: قفل مؤقت في الفهرس. صورة سليمة تعذّرت لأن كاتباً آخر
        كان يدفع معاملته ليست صورة فاشلة، فتٌعاد إلى الطابور بدل أن تُسجَّل.

        ويسلّم الواجهة أمرين لا واحداً: النصّ الخام كما جاء من النظام، وهو ما
        يُحفظ في السجل لمن يقرأه بعد شهور، والاستثناء نفسه لتصوغ منه الواجهة
        جملة عربية. لو صاغ العامل الجملة لصارت هي المحفوظة، ولضاع السبب الذي
        يعرفه القارئ ولا يعرفه المستخدم.
        """
        raw = failure_record(error) if error is not None else note
        if self.retry.accepts(raw):
            with self._lock:
                # يبقى في ``_queued`` (فهو في العمل)، ويُعاد بعد مهلة قصيرة.
                self._queued.add(rel_path)
                self.retry.schedule(rel_path)
            self._event.set()
            return True
        self.failed += 1
        # تسجيل الفشل في الفهرس: لو تعذّر (فهرس مغلق أو مشغول) فالشاشة قالت
        # السبب بالفعل، وإسقاط العامل لا يُصلح سجلاً.
        with contextlib.suppress(Exception):
            self.library.record_thumb_failure(rel_path, raw)
        if self.on_failed is not None:
            with contextlib.suppress(Exception):  # pragma: no cover - نافذة أُغلقت
                self.on_failed(rel_path, raw, error)
        return False

    @property
    def running(self) -> bool:
        """هل الخيط حيّ الآن؟ «جاري التجهيز» ادّعاء عن هذا، لا عن عدد الصور."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def pending(self) -> int:
        with self._lock:
            return len(self._queue)

    @property
    def retry_delay(self) -> float:
        """مهلة الإعادة: الرقم في ``TransientRetry``، وهذا اسمه لمن يقيسه."""
        return self.retry.delay

    @property
    def _retry(self) -> dict[str, float]:
        """جدول الإعادات المنتظرة: في الكائن، وهذا اسمه القديم لمن يقيسه."""
        return self.retry._due

    # -- الحلقة -----------------------------------------------------------

    def _promote_retries(self) -> None:
        """يعيد إلى الطابور ما حان وقته من فشل عابر، فلا يُعاد فوراً."""
        now = time.monotonic()
        with self._lock:
            due = self.retry.take_due(now)
            for rel_path in due:
                if rel_path not in self._queue:
                    self._queue.append(rel_path)
        if due:
            self._event.set()

    def _wait_seconds(self) -> float:
        """مدة انتظار العامل: أقرب إعادة مستحقة، أو ثانية كاملة."""
        with self._lock:
            return self.retry.wait_seconds(time.monotonic())

    def _take(self) -> str | None:
        with self._lock:
            if self._queue:
                return self._queue.popleft()
        return None

    def _refill(self) -> bool:
        """يجلب دفعة من المتأخرات إلى آخر الطابور، ويعيد True إن وجد شيئاً."""
        try:
            batch = self.library.next_missing_thumbs(self.batch)
        except Exception:  # pragma: no cover - الفهرس مغلق
            return False
        with self._lock:
            for rel_path in batch:
                if rel_path in self._queued:
                    continue
                self._queued.add(rel_path)
                self._queue.append(rel_path)
            return bool(self._queue)
    def _process_one(self, rel_path: str) -> None:
        entry = self.entry_for(rel_path)
        if entry is None:
            # لم تعد في المكتبة: نُقلت أو ذُهب بها إلى السلة. ليست فشلاً.
            return
        if self.library.ensure_thumbnail(entry) is None:
            if self.entry_for(rel_path) is None:
                # الصورة لم تعد في المكتبة في أثناء البناء: ليست فشلاً.
                return
            raise ThumbNotMade("لم تُصنع المصغرة")
        if self.fit_wanted:
            # المصغرة الكاملة زيادة للعرض بنسبة الصورة، لا المصغرة نفسها:
            # فشلها يترك التفاصيل تعرض المربّعة بدلها، وهو نقص لا عطل.
            # وتسجيلها فشلاً أسوأ من الابتلاع، لأن السجل يمنع إعادة المحاولة
            # إلى الأبد، والطلب التالي يعيدها.
            with contextlib.suppress(Exception):
                self.library.ensure_fit_thumbnail(entry)
        self.made += 1
        if self.on_ready is not None:
            # الواجهة قد تكون أُغلقت في منتصف الدفعة
            with contextlib.suppress(Exception):  # pragma: no cover
                self.on_ready(entry)


    def _loop(self) -> None:
        while not self._stop.is_set():
            self._promote_retries()
            rel_path = self._take()
            if rel_path is None:
                if not self._refill():
                    self._promote_retries()
                    self._event.wait(self._wait_seconds())
                    self._event.clear()
                    continue
                rel_path = self._take()
                if rel_path is None:
                    continue
            retrying = False
            try:
                # العقد في ``run_batch``: عنصر يفشل يُسمّى ويُقال سببه ويُتجاوز،
                # فلا يُسقط صورةً واحدة عاملَ المصغرات عن كل الصور بعدها.
                run = run_batch([rel_path], self._process_one)
                for failure in run.failures:
                    retrying = self._report_failure(rel_path, failure.error) or retrying
            finally:
                with self._lock:
                    # فشل عابر يبقى في العمل حتى يحين وقته؛ غيره يخرج.
                    if not retrying:
                        self._queued.discard(rel_path)
                        # نجح: أي إعادة منتظرة له صارت عملاً مكرراً. النافذة
                        # التي تُنتجها خطوتان (ترقية ثم إضافة) تُغلق هنا.
                        self.retry.clear(rel_path)
        # اتصال الفهرس الذي فتحه هذا الخيط يُغلق معه
        self.library.close_thread_connection()
