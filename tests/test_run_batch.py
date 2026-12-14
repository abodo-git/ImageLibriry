"""عقد واحد للدفعات: عنصر يفشل لا يُسقط الباقي، ويُسمّى ويُقال سببه.

كتب هذا المستودع الحلقة نفسها في سبعة مواضع، وكلٌّ بترتيب مختلف من الأنواع:
واحد لا يلتقط sqlite3.Error فيتوقف التراجع عند أول قفل، وآخر يلتقط ثلاثة
أنواع ولا يلتقط غيرها. الاختبار هنا يُكتب مرة واحدة على العقد، ومواضع
الاستخدام تُثبت أنها تستعمله باختباراتها.
"""

from __future__ import annotations

import sqlite3

from core import run_batch


class Item:
    def __init__(self, name: str) -> None:
        self.name = name


def test_a_failing_item_does_not_stop_the_batch_and_is_named() -> None:
    items = [Item("أ"), Item("ب"), Item("ج")]
    seen: list[str] = []

    def action(item: Item) -> None:
        if item.name == "ب":
            raise sqlite3.OperationalError("database is locked")
        seen.append(item.name)

    run = run_batch(items, action)

    assert seen == ["أ", "ج"], "توقفت الدفعة عند أول فشل"
    assert run.done == 2
    assert len(run.failures) == 1
    failure = run.failures[0]
    assert failure.item.name == "ب"
    assert "مشغول" in failure.reason, failure.reason


def test_an_unexpected_exception_is_named_in_arabic_not_by_its_type() -> None:
    items = [Item("أ")]

    def action(item: Item) -> None:
        raise RuntimeError("boom")

    run = run_batch(items, action)

    assert run.done == 0
    assert len(run.failures) == 1
    reason = run.failures[0].reason
    assert reason and "RuntimeError" not in reason, reason


def test_the_batch_stops_when_asked_and_says_so() -> None:
    items = [Item(str(index)) for index in range(5)]
    seen: list[str] = []

    def action(item: Item) -> None:
        seen.append(item.name)

    run = run_batch(items, action, should_stop=lambda: len(seen) >= 2)

    assert seen == ["0", "1"], seen
    assert run.done == 2
    assert run.cancelled is True


def test_progress_gets_the_index_and_the_item() -> None:
    items = [Item("أ"), Item("ب")]
    seen: list[tuple[int, str]] = []

    def action(item: Item) -> None:
        pass

    run = run_batch(items, action, progress=lambda index, item: seen.append((index, item.name)))

    assert seen == [(0, "أ"), (1, "ب")]
    assert run.done == 2
