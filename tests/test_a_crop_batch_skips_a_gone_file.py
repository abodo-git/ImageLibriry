"""قاعدة: قصّ المجموعة يتخطّى ما ذهب ملفه ويقول، ولا يفتح شاشة على لا شيء.

قيس قبل الإصلاح (15:34):
- الصورة الغائبة في أول المحدَّد لم تكن تُفصل قبل الفتح، فتُفتح شاشة قصّ على
  ملف ليس هناك.
- والغائبة في منتصف الطابور: ``show_crop`` تفشل **بعد** أن تضبط ``current``،
  فتظل الشاشة تعرض الصورة السابقة، ويعمل «حفظ» على الصورة التالية الغائبة،
  والعدّاد يقول «2 من 3» وقد قُصّت واحدة — رقم يعدّ ما لم يقع.

والقاعدة هي نفسها في التدوير والتصدير والحذف: يُفصل قبل العمل، ويُقال، ولا
يُعدّ الغائب مقصوصاً.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
from test_batch_actions_skip_a_vanished_file import build, select_all, texts

from ui.base import GONE_FILE


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def said(page) -> str:
    return " ".join(texts(page.dialogs[-1])) if page.dialogs else ""


def test_a_gone_photo_is_skipped_before_the_batch_opens(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        entries = library.all_entries()
        victim = entries[0]  # أول المحدَّد: كان يُفتح عليه القصّ
        victim.path.unlink()
        select_all(app, library)

        app._batch_crop(None)

        assert app.current is not None
        assert app.current.rel_path != victim.rel_path, "فُتحت شاشة على صورة غائبة"
        assert victim.rel_path not in [entry.rel_path for entry in app.crop_queue]
        assert app.crop_total == 2, app.crop_total  # المقام يقيس ما سيُقصّ
        assert victim.name in said(page), said(page)
        assert GONE_FILE in said(page), said(page)
    finally:
        library.close()


def test_a_photo_that_vanishes_mid_batch_is_skipped_and_the_count_stays_true(
    tmp_path: Path,
) -> None:
    app, page, library = build(tmp_path)
    try:
        select_all(app, library)
        app._batch_crop(None)
        assert app.crop_total == 3

        following = app.crop_queue[0]
        following.path.unlink()

        app._advance_crop_queue()

        assert app.current.rel_path != following.rel_path, "وُقف على الصورة الغائبة"
        # المقام طُرح منه الغائب: صورتان قابلتان للقصّ، وهذه الثانية منهما.
        assert app.crop_total == 2, app.crop_total
        position = app.crop_total - len(app.crop_queue)
        assert position == 2, (position, app.crop_total, len(app.crop_queue))
        assert app.crop_queue == []
        assert following.name in said(page), said(page)

        # والنهاية لا تترك مقاماً معلّقاً لشاشة قصّ قادمة.
        app._advance_crop_queue()
        assert app.crop_total == 0
    finally:
        library.close()


def test_all_gone_says_so_and_opens_no_crop_screen(tmp_path: Path) -> None:
    app, page, library = build(tmp_path)
    try:
        for entry in library.all_entries():
            entry.path.unlink()
        select_all(app, library)

        app._batch_crop(None)

        assert app.current is None, "فُتحت شاشة قصّ وفي المحدَّد ملف غائب كله"
        assert app.crop_total == 0
        assert GONE_FILE in said(page), said(page)
        assert "3" in said(page), said(page)
    finally:
        library.close()
