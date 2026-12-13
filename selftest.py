"""اختبار الأداء: جولة واحدة على مهام البرنامج الحقيقية، وسجل واحد يُرسَل.

القواعد التي بُني عليها:
- يقرأ فقط. لا يحرّك ملفاً ولا يعيد تسميته ولا يحذفه، ولا يكتب داخل مكتبة
  المستخدم، ولا يترك مصغّرة أو كاشاً وراءه. خطوة «scan» تمشي على المجلد
  بالقراءة وحدها، لأن الفحص الحقيقي يكتب في الفهرس.
- البيئة مرة واحدة في الأعلى، وكل خطوة بزمنها وعدد ما عملت عليه.
- كل استثناء يُكتب مع أثره وموضعه، والجولة تكمل بعده.
- الإيقاف يترك ما قِيس مكتوباً، والحجم محدود، وفشل الكتابة نفسها لا يصل إلى
  الواجهة.
- لا محتوى صور في السجل: مسارات وأعداد وأحجام فقط.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import platform
import sys
import time
import traceback
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import flet

import capture
import core

# سقف الحجم: ملف يُرسَل بالبريد لا يصير أرشيفاً.
MAX_LOG_BYTES = 512 * 1024
# عدد المصغّرات التي تُقرأ في الخطوة: عيّنة تكفي لقياس زمن القراءة.
THUMB_SAMPLE = 50
TRUNCATED_LINE = "truncated: log size limit reached\n"

Step = tuple[str, Callable[[Any], tuple[int, str]]]


def default_log_path() -> Path:
    """السجل في مجلد إعدادات البرنامج، خارج مكتبة المستخدم دائماً."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return core.settings_file().parent / f"selftest-{stamp}.log"


def ram_bytes() -> int:
    """ذاكرة الجهاز بالبايت، بلا حزمة إضافية: ويندوز بنظام، ولينكس بملف."""
    # ذاكرة الجهاز تُقرأ بأفضل جهد: لو غابت الوظيفة أو الملف كُتب «غير
    # معروف» في السجل، ولا تُسقط الجولة.
    with contextlib.suppress(Exception):
        if sys.platform == "win32":

            class _Memory(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Memory()
            status.dwLength = ctypes.sizeof(_Memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys)
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    return 0


# ---- الخطوات: قراءة فقط، وكل واحدة تعيد (العدد، ملاحظة) -----------------


def step_open(library: Any) -> tuple[int, str]:
    """فتح الفهرس: ما يدفعه المستخدم ثمناً لفتح البرنامج على مكتبته."""
    indexed = library.count()
    entries = library.all_entries()
    return len(entries), f"indexed={indexed}"


def step_scan(library: Any) -> tuple[int, str]:
    """مشي للقراءة على مجلد الصور: عمل الفحص نفسه بلا كتابة في الفهرس."""
    files = 0
    total_bytes = 0
    for dirpath, _dirnames, names in os.walk(library.data_dir):
        for name in names:
            if Path(name).suffix.lower() not in core.IMAGE_EXTENSIONS:
                continue
            files += 1
            # حجم ملف في العيّنة: ملف اختفى في أثناء المشي لا يُحسب، والعدد
            # يُقال في السطر نفسه.
            with contextlib.suppress(OSError):
                total_bytes += os.stat(os.path.join(dirpath, name)).st_size
    return files, f"bytes={total_bytes}"


def step_thumbnails(library: Any) -> tuple[int, str]:
    """قراءة مصغّرات موجودة: زمن المسار الذي تراه العين في الشبكة."""
    entries = library.all_entries()[:THUMB_SAMPLE]
    read = 0
    total_bytes = 0
    for entry in entries:
        path = library.thumbnail_path_for(entry.rel_path)
        # قراءة مصغرة في العيّنة: ملف اختفى أو أُقفل لا يُحسب، وعدد ما قُرئ
        # يُقال.
        with contextlib.suppress(OSError):
            total_bytes += len(path.read_bytes())
            read += 1
    return read, f"bytes={total_bytes}"


def step_search(library: Any) -> tuple[int, str]:
    entries = library.all_entries()
    if not entries:
        return 0, "empty_library=yes"
    query = Path(entries[0].rel_path).stem[:4]
    found = library.search(query)
    return len(found), f"query_len={len(query)}"


def step_duplicates(library: Any) -> tuple[int, str]:
    groups = library.duplicate_groups_live_paths()
    return len(groups), f"photos_in_groups={sum(len(group) for group in groups)}"


def step_capture(library: Any) -> tuple[int, str]:
    """مقارنة لونية واحدة: عمل البحث بالالتقاط بلا تصوير شاشة."""
    entries = library.all_entries()
    if not entries:
        return 0, "empty_library=yes"
    signature = library.colour_of(entries[0].rel_path)
    if signature is None:
        return 0, "no_signature=yes"
    found = library.colour_neighbours(
        signature, threshold=core.COLOUR_THRESHOLD_DEFAULT
    )
    return len(found), f"threshold={core.COLOUR_THRESHOLD_DEFAULT:.0f}"


def default_plan() -> list[Step]:
    return [
        ("open", step_open),
        ("scan", step_scan),
        ("thumbnails", step_thumbnails),
        ("search", step_search),
        ("duplicates", step_duplicates),
        ("capture", step_capture),
    ]


@dataclass
class SelfTest:
    """جولة واحدة: تكتب سطراً بعد كل خطوة، فلا يضيع ما قِيس إن أُوقفت."""

    library: Any
    log_path: Path | None = None
    plan: Iterable[Step] | None = None
    should_stop: Callable[[], bool] | None = None
    clock: Callable[[], float] = time.perf_counter
    steps: list[tuple[str, float, int]] = field(default_factory=list)
    stopped: bool = False
    truncated: bool = False
    log_error: str = ""
    _handle: Any = None
    _size: int = 0

    # ---- التشغيل ---------------------------------------------------------
    def run(self) -> Path:
        path = Path(self.log_path) if self.log_path else default_log_path()
        self._open(path)
        try:
            self._write(self._environment())
            for name, work in (self.plan if self.plan is not None else default_plan()):
                if self._stop_requested():
                    self.stopped = True
                    break
                self._run_step(name, work)
        except Exception:  # noqa: BLE001 - الجولة لا تُسقط البرنامج أبداً
            self.log_error = self.log_error or traceback.format_exc()
        finally:
            self._write(f"stopped: {'yes' if self.stopped else 'no'}")
            self._close()
        return path

    # ---- السجل -----------------------------------------------------------
    def _open(self, path: Path) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # newline="" يمنع تحويل \n إلى \r\n على ويندوز: السقف يُقاس
            # بالبايتات المكتوبة، والتحويل يجعل الملف أطول من الحساب ببايت لكل
            # سطر. قيس: 1201 مقابل سقف 1200، والفرق سطر واحد.
            self._handle = open(  # noqa: SIM115 - يُغلق في _close
                path, "w", encoding="utf-8", newline=""
            )
            self._size = 0
        except Exception:  # noqa: BLE001 - فشل الكتابة يُسجَّل ولا يُرفع
            self._handle = None
            self.log_error = traceback.format_exc()

    def _write(self, text: str) -> None:
        if self._handle is None:
            return
        try:
            if self.truncated:
                return
            payload = text if text.endswith("\n") else text + "\n"
            # السقف يحجز مكان سطر الإيقاف: مقارنة الحمولة وحدها تترك الملف
            # يتجاوز السقف بمقدار السطر الذي يُكتب بعده. قيس على ويندوز:
            # 1201 بايت مقابل سقف 1200، والسبب أن ترويسة السجل صارت أطول.
            marker = TRUNCATED_LINE.encode("utf-8")
            if self._size + len(payload.encode("utf-8")) > MAX_LOG_BYTES - len(marker):
                self.truncated = True
                self._handle.write(TRUNCATED_LINE)
                self._size += len(marker)
                self._handle.flush()
                return
            self._handle.write(payload)
            self._handle.flush()
            self._size += len(payload.encode("utf-8"))
        except Exception:  # noqa: BLE001 - السجل لا يُسقط الجولة
            self.log_error = self.log_error or traceback.format_exc()
            self._handle = None

    def _close(self) -> None:
        # إغلاق ملف السجل: فشله لا يغيّر ما كُتب فيه، والجولة تنتهي.
        with contextlib.suppress(Exception):
            if self._handle is not None:
                self._handle.close()
        self._handle = None

    # ---- الخطوات ---------------------------------------------------------
    def _stop_requested(self) -> bool:
        # سؤال «هل أُوقف؟» لا يُسقط الجولة: لو رفع المستدعي خطأً فالجواب لا،
        # والبديل إيقاف بلا طلب.
        with contextlib.suppress(Exception):
            return bool(self.should_stop is not None and self.should_stop())
        return False

    def _run_step(self, name: str, work: Callable[[Any], tuple[int, str]]) -> None:
        started = self.clock()
        try:
            count, note = work(self.library)
        except Exception:  # noqa: BLE001 - الخطوة الفاشلة تُسجَّل والجولة تكمل
            self._write(f"error step {name}:\n{traceback.format_exc()}")
            return
        seconds = self.clock() - started
        self.steps.append((name, seconds, count))
        suffix = f" {note}" if note else ""
        self._write(f"step {name}: {seconds:.4f} s count={count}{suffix}")

    # ---- البيئة ----------------------------------------------------------
    def _environment(self) -> str:
        lines = [
            "ImageLibrary performance self-test",
            f"started: {datetime.now().isoformat(timespec='seconds')}",
            f"app_version: {core.APP_VERSION}",
            f"python: {platform.python_version()}",
            f"flet: {getattr(flet, '__version__', 'unknown')}",
            f"platform: {platform.platform()}",
            f"windows_build: {platform.version() if sys.platform == 'win32' else 'n/a'}",
            f"dpi_awareness: {capture.AWARENESS_MODE or 'n/a'}",
            f"monitors: {self._monitors()}",
            f"cpu: {platform.processor() or 'unknown'} cores={os.cpu_count() or 0}",
            f"ram_bytes: {ram_bytes()}",
            f"library_root: {getattr(self.library, 'root', '?')}",
            f"photos: {self._photos()}",
        ]
        return "\n".join(lines)

    def _photos(self) -> int:
        # عدد الصور في الترويسة: لو تعذّر يُكتب 0، ولا تُسقط الجولة.
        with contextlib.suppress(Exception):
            return int(self.library.count())
        return 0

    def _monitors(self) -> str:
        # شاشات الجهاز في الترويسة: لو تعذّرت تُكتب «غير معروفة».
        with contextlib.suppress(Exception):
            layout = capture.monitors()
            parts = [
                f"{index}:(x={monitor.x},y={monitor.y},"
                f"w={monitor.width},h={monitor.height},scale={monitor.scale})"
                for index, monitor in enumerate(layout.monitors)
            ]
            return f"{len(layout.monitors)} {' '.join(parts)}"
        return "unknown"
