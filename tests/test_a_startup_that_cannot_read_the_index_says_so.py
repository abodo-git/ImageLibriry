"""قاعدة: فشل الفهرس عند الإقلاع يُقال، لا يُترك نافذة بلا كلمة.

قيس قبل الإصلاح (07:19): ``ImageLibraryApp(page)`` مع فهرس مقفل كان يرفع من
``main`` (``OperationalError: database is locked``)، والصفحة تبقى بمحتوى ناقص
ولا رسالة. وهي أسوأ لحظة يفشل فيها شيء: النافذة مفتوحة، ولا شيء يقول لماذا
لا صور.

والآن حوار «تعذّر فتح المكتبة» يقول السبب بكلمات المستخدم، والقفل يُحرَّر
فيمكن إعادة الفتح. والطريق السليم لا يتغيّر: القفل يُسلَّم للتطبيق.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import flet as ft
import pytest
from test_ui_flows import FakePage

import main as app_module


class FreeLock:
    """قفل يُمنح مرة واحدة، ويُسجَّل تحريره."""

    last: FreeLock | None = None

    def __init__(self, path: Path) -> None:
        self.path = path
        self.released = False
        FreeLock.last = self

    def acquire(self) -> bool:
        return True

    def release(self) -> None:
        self.released = True


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)
    monkeypatch.setattr(app_module, "SingleInstance", FreeLock)


def test_a_locked_index_at_startup_is_said(tmp_path: Path, monkeypatch) -> None:
    def refuse(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app_module, "ImageLibraryApp", refuse)
    page = FakePage()

    app_module.main(page)  # لا استثناء يخرج إلى الحلقة

    dialog = page.dialogs[-1]
    assert isinstance(dialog, ft.AlertDialog), dialog
    assert dialog.title.value == "تعذّر فتح المكتبة"
    text = dialog.content.value
    assert "مشغول" in text, text
    assert "database is locked" not in text, text
    assert FreeLock.last is not None and FreeLock.last.released, (
        "بقي القفل مأخوذاً بعد فشل الإقلاع"
    )


def test_a_good_startup_still_gets_the_lock(tmp_path: Path, monkeypatch) -> None:
    """الحارس لا يبتلع الطريق السليم: القفل يُسلَّم للتطبيق كما كان."""
    made: list[object] = []

    class App:
        def __init__(self, page) -> None:
            self.instance_lock = None
            made.append(self)

    monkeypatch.setattr(app_module, "ImageLibraryApp", App)
    page = FakePage()

    app_module.main(page)

    assert len(made) == 1
    assert made[0].instance_lock is FreeLock.last
    assert FreeLock.last is not None and not FreeLock.last.released
    assert page.dialogs == [], "ظهر حوار فشل في إقلاع سليم"
