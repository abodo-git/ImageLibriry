"""زر «إيقاف» في حوار الدفعات: يوقف فعلاً، ويحفظ ما تمّ، ويقول أين وقف.

ثلاثة أسئلة على الزرّ نفسه، وتُقاس هنا معاً لا واحدة واحدة:

1. هل يوقف؟ الصور التي لم يصلها الدور تبقى كما كانت (`rotate == 0`)، ولا
   تُدوَّر كلها.
2. ماذا يبقى بعده؟ ما دُوّر قبل الإيقاف محفوظ في الفهرس، والصورة التي كانت
   جارية عند الضغط أُكملت ولم تُترك نصف مدوّرة.
3. هل يُغلق الحوار ويقول ما توقف؟ الحوار يبقى ما دامت صورة تُدوَّر، ثم يُغلق،
   والرسالة الأخيرة «أُوقف التدوير بعد N من M، وما دُوّر محفوظ كما هو».

القياس بحقنة تُبطئ الصورة الواحدة (0.6 ثانية)، والضغط في منتصف صورة جارية،
فيكون العمل جارياً باليقين لا بالحظ.
"""

from __future__ import annotations

import time
from pathlib import Path

import flet as ft
import pytest
from PIL import Image, ImageDraw
from test_stop_waits_then_says_what_stopped import (
    RealThreadPage,
    alerts,
    buttons,
    label,
    texts,
    wait_until,
)

import core
import main as app_module
from core import Library, photo_count


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)


def library_with_six(tmp_path: Path) -> Library:
    """صور غير متناظرة: صورة لون واحد لا يتغيّر ملفها بالتدوير."""
    root = tmp_path / "lib"
    for index in range(1, 7):
        path = root / "Data" / "a" / f"p{index}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = Image.new("RGB", (160, 120), (index * 30, 20, 40))
        ImageDraw.Draw(picture).rectangle([0, 0, 50, 40], fill=(250, 250, 250))
        picture.save(path)
    return Library(root=root, scan_now=True)


def test_the_batch_stop_stops_keeps_what_it_did_and_says_where(tmp_path, monkeypatch):
    library = library_with_six(tmp_path)
    entries = library.all_entries()
    # بصمات الألوان تُحسب هنا قبل إنشاء التطبيق، فلا يبقى عمل خلفي يكتب في
    # الفهرس أثناء القياس. بلا هذا قيس قفلُ فهرس لا سلوك زرّ: «فهرس المكتبة
    # مشغول بعملية أخرى» على آخر صورة.
    library.fill_missing_colours()
    assert len(entries) == 6

    real_rotate = core.Library.rotate_entry
    state = {"in_flight": False, "done": 0}

    def slow_rotate(self, entry, steps: int = 1):
        state["in_flight"] = True
        try:
            time.sleep(0.6)
            return real_rotate(self, entry, steps)
        finally:
            state["in_flight"] = False
            state["done"] += 1

    monkeypatch.setattr(core.Library, "rotate_entry", slow_rotate)

    page = RealThreadPage()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app.selected = {entry.rel_path: entry for entry in entries}
    try:
        app._batch_rotate(None)
        assert wait_until(lambda: alerts(page)), "لم يُفتح حوار التدوير"
        assert wait_until(lambda: state["in_flight"]), "لم تبدأ صورة"

        dialog = alerts(page)[-1]
        stop = next(b for b in buttons(dialog) if label(b) == "إيقاف")
        done_at_click = state["done"]
        stop.on_click(None)

        # (1) الضغط وقع وصورة جارية: الحوار مفتوح، والعمل جارٍ، والكلمة تنتظر.
        assert state["in_flight"], "الضغط وقع بعد أن انتهت الصورة الجارية"
        assert alerts(page), "أُغلق الحوار في اللحظة نفسها التي ضُغط فيها"
        assert any("بعد الصورة الحالية" in text for text in texts(dialog)), texts(dialog)

        # (2) في منتصف الصورة الجارية: الحوار ما زال مفتوحاً.
        time.sleep(0.2)
        assert state["in_flight"], "انتهت الصورة الجارية قبل أن تُقاس"
        assert alerts(page), "أُغلق الحوار والعمل جارٍ"

        # (3) بعد أن وقف: أُغلق، والصورة الجارية أُكملت، والرسالة تقول أين وقف.
        assert wait_until(lambda: not alerts(page), timeout=20.0), "بقي الحوار"
        assert state["done"] > done_at_click, "لم تُكمل الصورة التي كانت جارية"
        page.join()
        assert wait_until(
            lambda: any("أُوقف التدوير" in text for text in texts(page.dialogs[-1])),
            timeout=5.0,
        ), texts(page.dialogs[-1])
        said = " ".join(texts(page.dialogs[-1]))
        rotated = [entry for entry in library.all_entries() if entry.rotate]
        assert 0 < len(rotated) < 6, f"لم يتوقف التدوير: دُوّرت {len(rotated)} من 6"
        assert "وما دُوّر محفوظ كما هو" in said, said
        expected = (
            f"أُوقف التدوير بعد {photo_count(len(rotated), accusative=True)}"
            f" من {photo_count(6)}"
        )
        assert expected in said, said
        # والباقي لم تُمسّ: صورة لم يصلها الدور بقيت بلا تدوير.
        assert len(rotated) == state["done"], (len(rotated), state["done"])
    finally:
        page.join()
        library.close()
