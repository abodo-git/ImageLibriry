"""ميزانية رسم الشاشتين: عدد الاستعلامات، والوقت، على مكتبة مبنيّة.

الشريحتان تُبنيان داخل ``_refresh_list``، وهي تعمل عند كل ضغطة بطاقة في وضع
التحديد وعند كل تغيير فلتر. فاستعلام يزحف إلى هناك لا يظهر كخطأ بل كبطء،
والبطء لا يُصطاد بالعين.

والرقمان:
- الاستعلامات: ثلاثة كحد أقصى لعدّي الشريحتين معاً (هذا هو النصف الحتمي).
- الوقت: أقل من 30 مللي لـ3,000 صفّ، أي أربعة أضعاف المقيس (7.6 مللي)، لا على
  الحافة: اختبار توقيت على الحافة يفشل على جهاز مشغول لا على كود سيّئ، وأول
  مرة يفشل كذبة يُشطب الحارس كله. والكود القديم (سرد شجرة المصغرات) كان 43.1
  مللي، فالميزانية تفشله وتمرّر الجديد بثلاثة أضعاف.

ورسالة الفشل تطبع التكلفة لكل صفّ، فيُشتقّ رقم 24,000 منها بدل أن يُخمَّن.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path

import core
from core import Library

ROWS = 3000
QUERY_BUDGET = 3
# الميزانية مقيسة لكل نظام لا موحَّدة: كل صفّ يُقاس بنداء نظام، وويندوز أغلى
# فيه بستة أضعاف. قيس على مشغّل ويندوز 47.0 مللي (15.7 ميكرو للصفّ) حيث كان
# لينكس 7.2، فميزانية واحدة كانت ستُسقط ويندوز دائماً أو تمرّر لينكس دائماً.
TIME_BUDGET_MS = 60.0 if os.name == "nt" else 30.0
# عدد المحاولات، والأرخص هو المُقاس: قياس واحد على مشغّل مزدحم يقيس الازدحام.
RUNS = 3


def make_library(root: Path, rows: int = ROWS) -> Library:
    (root / "Data").mkdir(parents=True, exist_ok=True)
    library = Library(root=root)
    library.thumbs_dir.mkdir(parents=True, exist_ok=True)
    for index in range(rows):
        rel_path = f"d/IMG_{index:05d}.jpg"
        library._insert_entry(
            rel_path, f"صورة {index}", datetime(2026, 1, 1), date_source="name"
        )
        if index % 2 == 0:
            thumb = library.thumbs_dir / core.thumb_file_name(rel_path)
            thumb.write_bytes(b"x")
            library.conn.execute(
                "UPDATE items SET thumb = ? WHERE rel_path = ?",
                (library._thumb_rel(thumb), rel_path),
            )
    library.conn.commit()
    # ``load`` حُذف (قرار 64): فهرس مفتوح من جديد هو ما تقرأه الشاشة عند الإقلاع.
    library.close()
    library = Library(root=root, scan_now=False)
    return library


def measure(library: Library) -> tuple[float, int]:
    """(مللي ثانية لعدّي الشريحتين، عدد الاستعلامات المنفَّذة)"""
    statements: list[str] = []
    library.conn.set_trace_callback(statements.append)
    try:
        start = time.perf_counter()
        library.paths_without_thumbnail()
        library.paths_with_guessed_date()
        elapsed = (time.perf_counter() - start) * 1000
    finally:
        library.conn.set_trace_callback(None)
    return elapsed, len(statements)


def test_the_two_chips_cost_three_queries_at_most(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        _elapsed, queries = measure(library)
        assert queries <= QUERY_BUDGET, (
            f"عدّ الشريحتين نفّذ {queries} استعلاماً، والميزانية {QUERY_BUDGET}"
        )
        assert queries >= 1, "لم يُنفَّذ أي استعلام: العدّاد نفسه لا يعمل"
    finally:
        library.close()


def best_of(library: Library, runs: int = RUNS) -> tuple[float, int, list[float]]:
    """أرخص قياس من عدة محاولات، وكلها في الرسالة.

    ضجيج المشغّل يزيد الوقت ولا ينقصه، فالأرخص أقرب إلى كلفة الكود؛ وارتفاع
    الأرخص أيضاً هو ما يمسك تراجعاً حقيقياً. وأول مرة فشل هذا الاختبار كانت
    على مشغّل ويندوز مزدحم: 66.5 مللي والميزانية 60، والقياس الأصلي 47 — أي
    أن الحارس أمسك ازدحام المشغّل لا الكود. والقائمة في الرسالة تجعل الفرق
    بين الحالتين مقروءاً: ثلاثة أرقام متقاربة ضجيج، وثلاثة مرتفعة تراجع.
    """
    samples: list[float] = []
    queries = 0
    for _ in range(runs):
        elapsed, queries = measure(library)
        samples.append(elapsed)
    return min(samples), queries, samples


def test_the_two_chips_stay_inside_the_time_budget(tmp_path: Path) -> None:
    library = make_library(tmp_path / "lib")
    try:
        elapsed, _queries, samples = best_of(library)
        per_row = elapsed / ROWS
        assert elapsed < TIME_BUDGET_MS, (
            f"عدّ الشريحتين {elapsed:.1f} مللي لـ{ROWS} صفّاً"
            f" ({per_row * 1000:.1f} ميكرو للصفّ، أي نحو"
            f" {per_row * 24000:.0f} مللي لـ24,000)، والميزانية"
            f" {TIME_BUDGET_MS:.0f} مللي."
            f" المحاولات: {', '.join(f'{value:.1f}' for value in samples)}"
        )
    finally:
        library.close()


def test_the_best_of_three_ignores_a_slow_run_but_not_a_slow_code(
    tmp_path: Path, monkeypatch
) -> None:
    """الضابط: محاولة واحدة مزدحمة لا تُسقط الحارس، وثلاث مرتفعة تُسقطه.

    الأرخص هو ما يُقاس، فمحاولة أُضيف إليها تأخّر صناعي لا تغيّر النتيجة؛ وإن
    كانت الثلاث جميعاً فوق الميزانية فالكود هو السبب، والأرخص فوقها أيضاً.
    """
    library = make_library(tmp_path / "lib", rows=10)
    try:
        readings = iter([90.0, 12.0, 15.0])

        def noisy(_library):
            return next(readings), 1

        monkeypatch.setattr(sys.modules[__name__], "measure", noisy)
        elapsed, _queries, samples = best_of(library, runs=3)
        assert samples == [90.0, 12.0, 15.0]
        assert elapsed == 12.0, "أُخذ القياس المزدحم"

        slow = iter([90.0, 95.0, 88.0])
        monkeypatch.setattr(
            sys.modules[__name__], "measure", lambda _library: (next(slow), 1)
        )
        elapsed, _queries, _samples = best_of(library, runs=3)
        assert elapsed > TIME_BUDGET_MS, "ثلاث محاولات بطيئة يجب أن تُسقط الحارس"
    finally:
        library.close()
