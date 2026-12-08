"""توزيع الصور صفوفاً مبرَّرة: كل صف يملأ العرض، والارتفاع يبقى قريباً من الهدف.

هذا حساب خالص بلا واجهة، لأن الخطأ فيه لا يُرى إلا بعين: صفّ لا يملأ العرض
يترك فجوة، وصفّ قصير يدفع بقية الصفحة، وصورة واحدة عريضة تُحسب خطأً فتُمدّ إلى
ارتفاع النافذة. الأرقام هنا تُقاس في الاختبارات، ثم تُرسم مرة واحدة.
"""

from __future__ import annotations

from dataclasses import dataclass

# نسبة العرض المتاحة التي يقبلها الصف الأخير قبل أن يُترك قصيراً بدل أن يتمدد.
MAX_LAST_STRETCH = 1.0


@dataclass(frozen=True)
class JustifiedRow:
    """صف واحد: صوره بالترتيب، ارتفاعه، وعرض كل صورة فيه."""

    indices: tuple[int, ...]
    height: float
    widths: tuple[float, ...]
    gap: float = 0.0

    @property
    def total_width(self) -> float:
        """عرض الصف كما يُرسم: الصور والفواصل بينها."""
        if not self.widths:
            return 0.0
        return sum(self.widths) + self.gap * (len(self.widths) - 1)


def pack_rows(
    aspects: list[float],
    width: float,
    target_height: float,
    gap: float = 8.0,
) -> list[JustifiedRow]:
    """يقسّم نسب الأبعاد إلى صفوف تملأ العرض بارتفاع قريب من الهدف.

    النسبة غير الصالحة (صفر أو سالبة أو مفقودة) تُعامل كمربع: صورة بلا مقاس
    معروف لا يجوز أن تُخرج صفاً بعرض لا نهائي.
    """
    if not aspects or width <= 0 or target_height <= 0:
        return []
    gap = max(gap, 0.0)
    rows: list[JustifiedRow] = []
    current: list[int] = []
    total = 0.0

    def close(height: float) -> None:
        widths = tuple(
            max(height * _aspect(aspects[index]), 1.0) for index in current
        )
        rows.append(JustifiedRow(tuple(current), height, widths, gap))

    for index, raw in enumerate(aspects):
        current.append(index)
        total += _aspect(raw)
        height = (width - gap * (len(current) - 1)) / total
        if height <= target_height:
            close(height)
            current = []
            total = 0.0
    if current:
        # الصف الأخير لا يتمدد: تمديده يكبّر صوره عن جاراتها في الصفحة نفسها.
        close(target_height)
    return rows


def _aspect(value: float) -> float:
    """النسبة كما تُستعمل: أي شيء غير موجب أو غير رقم يصير مربعاً."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    if number <= 0:
        return 1.0
    return number
