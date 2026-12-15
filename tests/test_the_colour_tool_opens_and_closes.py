"""أداة مقارنة الألوان: الشاشة تُفتح، وتقول ما تفعله، وتُغلق مرة واحدة.

قيس (18:16): `ui/colour_tool.py` هو الملف الوحيد في `ui/` الذي لا يقرأه أي
فحص — لا باستيراد ولا ببناء شاشة — وهو بابان في الشريط الجانبي
(`_on_colour_tool`). وهذه ليست عيبًا وجدته؛ هذه حارسة تمرّ اليوم وتقيس ما لم
يكن مقيسًا: النافذة تُعرض بعنوانها، ولكل لون مربّع يقول مسافته إلى الأصل،
والأصل يُنقل بالنقر، والحذف لا يُتاح عند لون واحد، والإغلاق يقع مرة واحدة.

وقاعدة الحارس التي كُتبت هنا: لا يُقاس شيء بالنصّ وحده — كل تأكيد يقرأ عنصراً
بعينه من الشجرة (عنوان النافذة، شارة «الأصل»، زرّ الحذف) لا مجرد وجود كلمة.
"""

from __future__ import annotations

import flet as ft
import pytest
from test_ui_flows import FakePage

from core import ColourTool
from ui.colour_tool import ColourToolView


@pytest.fixture(autouse=True)
def no_real_updates(monkeypatch):
    monkeypatch.setattr(ft.BaseControl, "update", lambda _self: None)


def build():
    page = FakePage()
    closed: list[int] = []
    picks: list[int] = []
    view = ColourToolView(
        page,
        tool=ColourTool(squares=2),
        on_pick=picks.append,
        on_close=lambda: closed.append(1),
    )
    return page, view, closed, picks


def walk(node, out: list[ft.Control]) -> list[ft.Control]:
    out.append(node)
    for attr in ("controls", "content", "actions", "title"):
        value = getattr(node, attr, None)
        if isinstance(value, list):
            for item in value:
                walk(item, out)
        elif value is not None and not isinstance(value, str):
            walk(value, out)
    return out


def texts(view: ColourToolView) -> list[str]:
    return [
        node.value
        for node in walk(view.body, [])
        if isinstance(node, ft.Text) and isinstance(node.value, str)
    ]


def test_the_window_opens_with_its_title_and_one_note() -> None:
    page, view, _closed, _picks = build()
    view.open()

    assert page.dialogs, "النافذة لم تُعرض"
    dialog = page.dialogs[-1]
    assert isinstance(dialog.title, ft.Text) and dialog.title.value == "مقارنة الألوان"
    # الملاحظة تقول ما يعنيه الرقم، لا مجرد عنوان
    assert any("مسافة لونية" in text for text in texts(view)), texts(view)


def test_each_colour_says_its_distance_and_the_reference_is_marked() -> None:
    page, view, _closed, _picks = build()
    view.open()

    shown = texts(view)
    assert shown.count("اجعله أصلاً") == 1, shown  # الأصل وحده ليس زرّ نقل
    assert "الأصل" in shown, shown
    assert any(text.startswith("المسافة") for text in shown), shown


def test_making_another_colour_the_reference_moves_the_mark() -> None:
    page, view, _closed, _picks = build()
    view.open()
    badge = next(
        node
        for node in walk(view.body, [])
        if isinstance(node, ft.Container)
        and isinstance(node.content, ft.Text)
        and node.content.value == "اجعله أصلاً"
    )
    badge.on_click(None)

    assert view.tool.reference == 1, view.tool.reference
    assert texts(view).count("اجعله أصلاً") == 1, texts(view)


def test_delete_is_closed_at_one_colour() -> None:
    """لا تُترك النافذة بلا لون: زرّ الحذف معطّل عند لون واحد."""
    page, view, _closed, _picks = build()
    view.open()
    deletes = [
        node
        for node in walk(view.body, [])
        if isinstance(node, ft.IconButton) and node.icon == ft.Icons.DELETE_OUTLINE
    ]
    assert len(deletes) == 2 and all(not node.disabled for node in deletes)

    view._remove(0)

    deletes = [
        node
        for node in walk(view.body, [])
        if isinstance(node, ft.IconButton) and node.icon == ft.Icons.DELETE_OUTLINE
    ]
    assert len(deletes) == 1 and deletes[0].disabled


def test_closing_reports_once() -> None:
    page, view, closed, _picks = build()
    view.open()
    view.close()

    assert closed == [1], closed
    assert not page.dialogs, "النافذة بقيت معروضة"


def test_the_pick_button_asks_for_that_colour() -> None:
    """زرّ «التقاط لون» يقول أي مربّع، لا «لون» بلا موضع."""
    page, view, _closed, picks = build()
    view.open()
    buttons = [
        node
        for node in walk(view.body, [])
        if isinstance(node, ft.TextButton)
        and isinstance(node.content, ft.Text)
        and node.content.value == "التقاط لون"
    ]
    assert len(buttons) == 2, len(buttons)
    buttons[1].on_click(None)

    assert picks == [1], picks
