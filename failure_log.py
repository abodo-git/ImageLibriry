"""سجل الفشل: كل فشل يراه صاحب المكتبة يترك سطراً يُقرأ وحده.

الشاشة تقول له ما جرى بالعربية وما يعمله؛ وهذا الملف يقول لمن يقرأه بعد
شهور ما لم تعد الشاشة تحمله: نوع الخطأ ونصّه الخام، والعملية التي فشلت،
والملف الذي فشل عليه، والوقت. وهو ما يجعل الجملة العامة في الشاشة («خطأ غير
متوقع لم يعرفه البرنامج») قابلة للتشخيص بدل أن تكون مكاناً يختفي فيه العطل.

قواعد صارمة: لا يرفع استثناءً أبداً (فشله يُنسى، فلا يضيف فشلاً إلى فشل)،
ولا يكتب محتوى صورة، ولا يتجاوز حدّاً للحجم، ولا يكتب داخل مجلدات الصور -
ومساره يُوجَّه من متغيّر بيئة كي لا تكتب الاختبارات في مجلد صاحبه.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import recorder

MAX_BYTES = 256 * 1024
TRUNCATED = "[السجل بلغ حده، وما بعده لم يُكتب]"
ENV_VAR = "IMAGELIBRARY_FAILURE_LOG"


def log_path() -> Path:
    """مكان السجل، أو المكان الذي يوجّهه الاختبار إليه."""
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override)
    return recorder.log_dir() / "failures.log"


def record(
    action: str, error: BaseException | None, name: str = "", detail: str = ""
) -> None:
    """سطر واحد عن فشل واحد: وقت، نوع، عملية، ملف، نصّ خام.

    ``error`` غائب حين لا يكون الفشل استثناءً (مصغرة رجع بانيها بلا صورة)،
    فيُكتب ``detail`` مكان النصّ الخام.
    """
    try:
        path = log_path()
        if path.exists() and path.stat().st_size > MAX_BYTES:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        kind = type(error).__name__ if error is not None else "-"
        raw = str(error) if error is not None else detail
        # سطر واحد لكل فشل: النصّ الخام قد يحمل أسطراً، والسطر المكسور يُفسد
        # قراءة الملف سطراً سطراً.
        raw = " ".join(raw.split())
        line = "\t".join(
            [
                time.strftime("%Y-%m-%d %H:%M:%S"),
                kind,
                action or "-",
                name or "-",
                raw or "-",
            ]
        )
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001 - السجل لا يُسقط البرنامج
        # فشل الكتابة يُنسى: إظهاره يضيف فشلاً إلى فشل، ولا شيء يُفعل به.
        return
