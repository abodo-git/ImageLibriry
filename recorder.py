"""سجل التشخيص: ملف واحد يقرأه من كتبه بدل أن يخمّن من صورة.

الغرض تشخيصي بحت: كل خطوة في الالتقاط تُكتب بما حاولت، وكم عنصراً عملت
عليه، وكم أخذت من الوقت، وهل نجحت. الأرقام التي لا نراها من هنا — مقاس
الشاشة، والتكبير، وحالة إدراك الدقة، وما أعاده التصوير — تُكتب كما أعادها
النظام، لا كما نفترضها.

قواعد صارمة: لا يرفع استثناءً أبداً (فشله يُكتب ويُنسى)، ولا يكتب محتوى
صورة، ولا يتجاوز حدّاً للحجم، ولا يكتب داخل مجلدات المستخدم.
"""

from __future__ import annotations

import os
import platform
import sys
import time
import traceback
from pathlib import Path
from typing import Any

import version

MAX_BYTES = 256 * 1024
TRUNCATED = "[السجل بلغ حده، وما بعده لم يُكتب]"


def log_dir() -> Path:
    """مكان واحد معروف للسجل، خارج مجلدات الصور."""
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "ImageLibrary" / "logs"
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "imagelibrary" / "logs"


def log_path(stamp: str | None = None) -> Path:
    moment = stamp or time.strftime("%Y%m%d-%H%M%S")
    return log_dir() / f"capture-{moment}.log"


class Recorder:
    """كاتب سجل لا يُسقط البرنامج: كل كتابة محاطة، والفشل يُسجَّل مرة واحدة."""

    def __init__(self, path: Path | None = None, limit: int = MAX_BYTES) -> None:
        self.path = Path(path) if path is not None else log_path()
        self.limit = limit
        self.written = 0
        self.failed = ""
        self.truncated = False
        self._handle: Any = None

    # ---- الكتابة -------------------------------------------------------
    def _open(self) -> Any:
        if self._handle is not None:
            return self._handle
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n": على ويندوز كان كل سطر يُكتب \r\n فيزيد حجم الملف
        # بايتاً عن المحسوب، فيصير رقم الحجم في آخر سطر كاذباً على جهازه وحده.
        self._handle = self.path.open("a", encoding="utf-8", newline="\n")
        return self._handle

    def write(self, line: str) -> None:
        if self.failed or self.truncated:
            return
        try:
            handle = self._open()
            text = line.rstrip("\n") + "\n"
            if self.written + len(text.encode("utf-8")) > self.limit:
                self.truncated = True
                handle.write(TRUNCATED + "\n")
                handle.flush()
                return
            handle.write(text)
            handle.flush()
            self.written += len(text.encode("utf-8"))
        except Exception as error:  # noqa: BLE001 - السجل لا يُسقط البرنامج
            self.failed = f"{type(error).__name__}: {error}"

    # ---- ما يُكتب ------------------------------------------------------
    def environment(self, dpi_mode: str = "", monitors: Any = None) -> None:
        """مرة واحدة في أول الملف: ما لا يتغيّر أثناء الجلسة."""
        self.write(f"== ImageLibrary {version.VERSION}")
        self.write(f"time: {time.strftime('%Y-%m-%d %H:%M:%S')}")
        self.write(f"platform: {platform.platform()}")
        self.write(f"python: {sys.version.split()[0]}")
        self.write(f"dpi_awareness: {dpi_mode or 'unknown'}")
        for monitor in monitors or []:
            self.write(
                "monitor: "
                f"x={monitor.x} y={monitor.y} w={monitor.width} h={monitor.height} "
                f"scale={monitor.scale} primary={monitor.primary}"
            )

    def step(
        self,
        name: str,
        *,
        count: int | None = None,
        ok: bool = True,
        seconds: float | None = None,
        detail: str = "",
    ) -> None:
        parts = [f"step: {name}"]
        if count is not None:
            parts.append(f"count={count}")
        if seconds is not None:
            parts.append(f"seconds={seconds:.3f}")
        parts.append("ok" if ok else "FAILED")
        if detail:
            parts.append(detail)
        self.write(" ".join(parts))

    def event(self, name: str, **fields: Any) -> None:
        rendered = " ".join(f"{key}={value}" for key, value in fields.items())
        self.write(f"event: {name} {rendered}".rstrip())

    def exception(self, where: str, error: BaseException) -> None:
        self.write(f"exception: {where} {type(error).__name__}: {error}")
        for line in traceback.format_exception(type(error), error, error.__traceback__):
            for part in line.rstrip("\n").splitlines():
                self.write(f"  {part}")

    def gap(self, name: str, seconds: float) -> None:
        self.write(f"gap: {name} seconds={seconds:.3f}")

    def close(self) -> None:
        """يُغلق الملف بعد أن يقول، في آخره، هل كُتب فعلاً وبأي حجم.

        ملف لم يُكتب كان يبقى صامتاً: من يفتح المجلد يجد شيئاً أو لا يجد، ولا
        يعرف أيهما خطأ. السطر الأخير يجيب من داخل الملف نفسه، والحجم المقروء
        من القرص لا من عدّادنا.
        """
        try:
            handle = self._handle
            if handle is not None:
                handle.flush()
                # الرقم حجم الملف النهائي لا حجمه قبل هذا السطر: السطر نفسه
                # يُحسب داخل الرقم قبل كتابته، فيطابق ما يراه من يفتح المجلد.
                marker = f"log: written path={self.path} bytes="
                before = os.fstat(handle.fileno()).st_size
                width = len(marker.encode("utf-8")) + 1  # +1 للسطر الجديد
                predicted = before + width
                for digits in range(1, 20):  # الرقم نفسه جزء من الحجم المحسوب
                    predicted = before + width + digits
                    if len(str(predicted)) == digits:
                        break
                line = f"{marker}{predicted}\n"
                if len(line.encode("utf-8")) + self.written <= self.limit:
                    handle.write(line)
                    handle.flush()
                    real = os.fstat(handle.fileno()).st_size
                    self.written = real
                    if real != predicted:  # رقم لا يطابق الملف لا يُترك بلا تصحيح
                        handle.write(f"log: size_check predicted={predicted} real={real}\n")
                        handle.flush()
        except Exception as error:  # noqa: BLE001 - السجل لا يُسقط البرنامج
            self.failed = self.failed or f"{type(error).__name__}: {error}"
        finally:
            try:
                if self._handle is not None:
                    self._handle.close()
            except Exception:  # noqa: BLE001 - إغلاق فاشل لا يهم أحداً
                pass
            finally:
                self._handle = None
