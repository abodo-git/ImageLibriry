"""قاعدة: حساب البصمات في الخلف لا يحجز كاتب الفهرس.

قيس قبل الإصلاح: حساب 150 صورة استغرق 11.2 ثانية، وفيها انتظر كاتب من اتصال
آخر 10 ثوانٍ ثم فشل بـ database is locked. الفهرس في WAL فالقراءة لا تتأثر،
لكن الكاتب واحد: معاملة واحدة تمتد دقائق على مكتبة حقيقية تعني أن الحذف
وإعادة التسمية وحفظ القص وكتابة المصغرات تفشل كلها في تلك النافذة.

هذا الاختبار يقيس ما يراه المستخدم: كتابة أثناء الحساب تنجح في وقت معقول،
والحساب ينتهي وقد مُلئت كل الصفوف.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image
from test_rotate_batch import FakePage

import core
import main as app_module
from core import Library


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def make_library(root: Path, count: int) -> Library:
    data = root / "Data" / "d"
    data.mkdir(parents=True)
    image = Image.new("RGB", (200, 150), (30, 90, 160))
    for index in range(count):
        image.save(data / f"2026-01-{index % 28 + 1:02d}_{index:05d}.jpg")
    return Library(root=root)


def test_a_write_from_another_connection_succeeds_while_the_backfill_runs(
    tmp_path: Path, monkeypatch
) -> None:
    """الكاتب الآخر لا ينتظر دقائق ولا يفشل: هذا ما كان يحدث قبل الدفع."""
    library = make_library(tmp_path, 300)
    library.conn.execute("UPDATE items SET colour = NULL")
    library.conn.commit()
    first = library.all_entries()[0].rel_path

    # كل بصمة تأخذ 10 مللي ثانية: ثلاث ثوانٍ من العمل، كنافذة حقيقية
    real = core.colour_signature

    def slow(path: Path, grid: int = 4) -> bytes | None:
        time.sleep(0.01)
        return real(path, grid)

    monkeypatch.setattr(core, "colour_signature", slow)

    outcome: dict[str, object] = {}

    def backfill() -> None:
        outcome["filled"] = library.fill_missing_colours()

    worker = threading.Thread(target=backfill)
    worker.start()
    try:
        time.sleep(0.3)
        other = sqlite3.connect(tmp_path / "library.db", timeout=2.0)
        started = time.time()
        try:
            other.execute(
                "UPDATE items SET rotate = 1 WHERE rel_path = ?", (first,)
            )
            other.commit()
        except sqlite3.OperationalError as exc:  # pragma: no cover - الفشل المقيس
            pytest.fail(f"الكاتب فشل أثناء الحساب: {exc}")
        finally:
            other.close()
        waited = time.time() - started
        # الحدّ يفصل ما كُتب الاختبار لأجله عن ضجيج المجدول: قبل الإصلاح كان
        # الكاتب ينتظر 10 ثوانٍ ثم يفشل بـdatabase is locked، وما يُقاس بعده
        # 0.02 ثانية لكل دفع. والثانية الواحدة كانت تفصل الاثنين، لكنها تسقط
        # على مجدول ويندوز المشترك: سقطت مرة عند 1.09 ثانية بلا عطل. فثلاث
        # ثوانٍ تفصل 10 عن 0.02 وتبقى تعني «لم ينتظر»، ولا تعني «انتظر قليلاً».
        assert waited < 3.0, (
            f"الكاتب انتظر {waited:.1f} ثانية: هذا انتظار احتجاز لا مهلة دفع"
        )
    finally:
        worker.join(timeout=30)

    assert outcome["filled"] == 300
    filled = library.conn.execute(
        "SELECT count(*) FROM items WHERE colour IS NOT NULL"
    ).fetchone()[0]
    assert filled == 300
    library.close()


def test_a_locked_thumbnail_is_retried_not_recorded(tmp_path: Path) -> None:
    """قفل مؤقت ليس فشلاً في الصورة: تُعاد ولا تُسجَّل «تعذّرت» أبداً."""
    library = make_library(tmp_path, 2)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        rel_path = library.all_entries()[0].rel_path
        app.thumbs._report_failure(rel_path, "database is locked")
        assert library.thumb_failure_map() == {}, "سُجّل قفل مؤقت فشلاً دائماً"
        assert rel_path in app.thumbs._queued, "لم تُعد الصورة إلى الطابور"
    finally:
        app.thumbs.stop()
        library.close()


@pytest.mark.parametrize(
    ("error", "recorded"),
    [
        # قفل عابر: الصفّ يبقى بلا بصمة ويُعاد في المرور التالي، ولا يُسجَّل
        (sqlite3.OperationalError("database is locked"), False),
        # عطل في الصورة نفسها: يُسجَّل بالسبب، وإلا اختفت من «قريبة لوناً» بلا كلمة
        (ValueError("cannot identify image file"), True),
    ],
)
def test_a_failure_is_recorded_only_when_it_is_not_a_lock(
    tmp_path: Path, monkeypatch, error: BaseException, recorded: bool
) -> None:
    """موضع النداء الثاني للشرط: البصمات تحكم كما يحكم العامل.

    كان مثبّتاً للعامل وحده؛ فلو غاب الفرع هنا لسُجّلت صورة سليمة «تعذّرت»
    أبداً لأن كاتباً آخر كان يدفع معاملته، ولا اختبار يسقط.
    """
    library = make_library(tmp_path, 1)
    library.conn.execute("UPDATE items SET colour = NULL")
    library.conn.commit()
    rel_path = library.all_entries()[0].rel_path
    calls = {"count": 0}

    def failing(path: Path, grid: int = 4):
        calls["count"] += 1
        raise error

    monkeypatch.setattr(core, "colour_signature_with_reason", failing)
    try:
        filled = library.fill_missing_colours()
    finally:
        monkeypatch.undo()

    assert calls["count"] > 0, "لم تقع الحقنة، فالاختبار لا يقيس شيئاً"
    assert filled == 0
    assert library.conn.execute(
        "SELECT count(*) FROM items WHERE colour IS NULL"
    ).fetchone()[0] == 1, "كُتبت بصمة لصورة لم تُقرأ"
    failures = library.colour_failure_map()
    if recorded:
        assert rel_path in failures, "عطل حقيقي لم يُسجَّل، فلا سبب على الشاشة"
        assert "identify" in failures[rel_path]
    else:
        assert failures == {}, "قفل عابر سُجّل فشلاً دائماً يعطّل إعادة المحاولة"
    library.close()


def test_the_yield_is_a_turn_given_away_not_a_retry(
    tmp_path: Path, monkeypatch
) -> None:
    """مهلة صغيرة بعد كل دفع، وليست إعادة: الصفوف كلها تُملأ ولا يُعاد شيء.

    القياس: كل دفع يُتبَع بمهلة ``COLOUR_COMMIT_YIELD`` - ترك الدور لكاتب آخر،
    لا انتظار نتيجة. ولذلك لا تُعاد صورة بسببها، ولا تُسجَّل. ولو صارت المهلة
    ثوانٍ لصار حساب مكتبة فيها آلاف الصور انتظاراً لا حساباً.
    """
    library = make_library(tmp_path, 20)
    library.conn.execute("UPDATE items SET colour = NULL")
    library.conn.commit()

    sleeps: list[float] = []
    real_sleep = time.sleep

    def counted(seconds: float) -> None:
        sleeps.append(seconds)
        real_sleep(0)

    # خمسة صفوف لكل دفع: أربعة دفعات لعشرين صورة
    monkeypatch.setattr(core, "COLOUR_COMMIT_ROWS", 5)
    monkeypatch.setattr(core.time, "sleep", counted)
    try:
        filled = library.fill_missing_colours()
    finally:
        monkeypatch.undo()

    assert filled == 20, "الدفعات تخلّفت عن صفوفها"
    assert library.conn.execute(
        "SELECT count(*) FROM items WHERE colour IS NULL"
    ).fetchone()[0] == 0
    assert sleeps, "لا مهلة بعد الدفع: الكاتب الآخر لا يجد دوره"
    assert all(seconds == core.COLOUR_COMMIT_YIELD for seconds in sleeps), sleeps
    assert len(sleeps) == 4, f"مهلة لكل دفع: {len(sleeps)} لأربعة دفعات"
    # المهلة جزء من الفاصل الذي يُدفع عنده، لا تأخيراً بين الصور
    assert core.COLOUR_COMMIT_YIELD < core.COLOUR_COMMIT_SECONDS
    library.close()


def test_the_bar_says_how_much_of_the_backfill_is_left(tmp_path: Path) -> None:
    """دقائق من القراءة لا تمرّ بلا كلمة: سطر يقول الباقي، ويزول عند الانتهاء."""
    library = make_library(tmp_path, 2)
    app = app_module.ImageLibraryApp(FakePage(), library=library, auto_scan=False)
    app.thumbs.stop()
    try:
        library.colour_backfill = (0, 2)
        app._refresh_alerts()
        said = " ".join(
            control.value
            for control in _walk(app.root.content)
            if isinstance(control, ft.Text)
        )
        assert "بصمة الألوان" in said
        assert "لا صور" not in said, "عند الصفر تُقرأ الجملة مكسورة"
        assert "صورتان" in said

        library.colour_backfill = (1200, 10_000)
        app._refresh_alerts()
        said = " ".join(
            control.value
            for control in _walk(app.root.content)
            if isinstance(control, ft.Text)
        )
        assert "بصمة الألوان" in said and "صورة" in said

        library.colour_backfill = None
        app._refresh_alerts()
        said = " ".join(
            control.value
            for control in _walk(app.root.content)
            if isinstance(control, ft.Text)
        )
        assert "بصمة الألوان" not in said, "بقي السطر بعد انتهاء الحساب"
    finally:
        app.thumbs.stop()
        library.close()


def _walk(control) -> list[object]:
    found: list[object] = []
    stack = [control]
    while stack:
        node = stack.pop()
        found.append(node)
        for attr in ("content", "controls"):
            child = getattr(node, attr, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None:
                stack.append(child)
    return found
