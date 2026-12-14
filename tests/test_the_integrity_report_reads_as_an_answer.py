"""تقرير المكتبة يُقرأ كجواب: ما وجده، وما يعنيه لصوري، والزرّ الذي يصلحه.

ثلاثة أجزاء لكل سطر. السطر الذي لا معنى له ولا زرّ يُحذف أو يُدمج، لا يُترك
ليكثر العدد. وأول حالة تُقاس: مكتبة سليمة — ماذا يقول التقرير حين لا شيء خطأ؟
جملة واحدة تُقرأ فيطمئن، ولا سطر تحتها.
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
from PIL import Image

import main as app_module
from core import IntegrityReport, Library
from ui.base import integrity_rows, integrity_sentence


def report_with(**fields) -> IntegrityReport:
    report = IntegrityReport()
    report.rows = 3
    for name, value in fields.items():
        setattr(report, name, value)
    return report


def test_a_sound_library_gets_one_sentence_and_no_rows() -> None:
    """الحالة الأولى: لا شيء خطأ. جملة واحدة، ولا سطر تحتها."""
    report = report_with()
    assert integrity_rows(report) == []
    sentence = integrity_sentence(report)
    assert sentence.endswith("بلا خلل."), sentence
    assert "\n" not in sentence, sentence


def test_every_row_says_what_it_found_what_it_means_and_its_button() -> None:
    """كل سطر: ما وجده، وما يعنيه، والزرّ — والزرّ موجود في البرنامج فعلاً."""
    report = report_with(
        missing=["a/خ.jpg"],
        untracked=["a/ط.jpg"],
        missing_in_trash=["b/ر.jpg"],
        no_thumbnail=["c/ع.jpg"],
        unreadable=["d/"],
    )
    rows = integrity_rows(report)
    assert len(rows) == 5, [row.found for row in rows]
    for row in rows:
        assert row.found, row
        assert row.meaning, row
        assert len(row.meaning) > 20, f"معنى قصير لا يقول شيئاً: {row.meaning}"
        if row.fix is not None:
            assert row.action, row
            assert hasattr(app_module.ImageLibraryApp, row.action), row.action


def test_a_row_without_a_button_still_says_what_it_means() -> None:
    """صفّ بلا ملف: لا زرّ يعيده، لكن المعنى مكتوب فالسطر يبقى."""
    rows = integrity_rows(report_with(missing=["a/خ.jpg"]))
    assert len(rows) == 1
    assert rows[0].fix is None
    assert "قرارك" in rows[0].meaning, rows[0].meaning


def test_thumbnails_are_one_row_not_three() -> None:
    """ثلاث حالات مصغرة، ومعناها واحد وزرّها واحد: سطر واحد لا ثلاثة."""
    rows = integrity_rows(
        report_with(
            no_thumbnail=["a/1.jpg"],
            stale_settings=["a/2.jpg"],
            unmeasured=["a/3.jpg"],
        )
    )
    assert len(rows) == 1, [row.found for row in rows]
    assert "3" in rows[0].found, rows[0].found
    assert rows[0].fix == "أعِد بناء المصغرات"


def test_the_section_draws_a_button_only_for_rows_that_have_a_fix(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "Data").mkdir(parents=True)
    Image.new("RGB", (60, 40), (10, 20, 30)).save(root / "Data" / "a.jpg")
    library = Library(root=root, scan_now=True)
    page = type(
        "P",
        (),
        {
            "dialogs": [],
            "update": lambda self: None,
            "add": lambda self, c: None,
            "show_dialog": lambda self, d: self.dialogs.append(d),
            "width": 1200,
            "height": 850,
            "rtl": False,
            "padding": None,
            "bgcolor": None,
            "theme_mode": None,
            "window": type("W", (), {"width": 1200, "height": 850})(),
            "services": type("S", (), {})(),
        },
    )()
    app = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    app.thumbs.stop()
    app._colour_stop.set()
    try:
        app._integrity_section()
        app._integrity_done(report_with(no_thumbnail=["a/1.jpg"]), "")
        box = app._integrity_rows_box
        assert len(box.controls) == 1
        labels = [
            control.content if isinstance(control.content, str) else control.content.value
            for control in box.controls[0].controls
            if isinstance(control, ft.TextButton)
        ]
        assert labels == ["أعِد بناء المصغرات"], labels

        app._integrity_done(report_with(missing=["a/1.jpg"]), "")
        assert len(app._integrity_rows_box.controls) == 1
        buttons = [
            control
            for control in app._integrity_rows_box.controls[0].controls
            if isinstance(control, ft.TextButton)
        ]
        assert buttons == [], "صفّ بلا إصلاح لا يُعطى زراً"

        app._integrity_done(report_with(), "")
        assert app._integrity_rows_box.controls == [], "مكتبة سليمة: لا سطر"
    finally:
        library.close()
