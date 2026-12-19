"""قاعدة: صورة التفاصيل تُكبَّر حول ما تحت المؤشر، وتُسحب بلا فراغ، وتُصفَّر
حين تُفتح صورة أخرى - ولا تعود إلى 1x حين تصل المعاينة الكاملة في الخلف.

لماذا هذه القاعدة: الشاشة تعيد بناء نفسها حين تصير المعاينة جاهزة، ومن كبّر
ليقرأ تفصيلاً صغيراً كان يعود إلى الحجم الكامل في منتصف القراءة بلا سبب.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
from PIL import Image
from test_rotate_batch import FakePage

import main as app_module
from core import Library


def library_with(count: int, tmp_path: Path, size=(1600, 1000)) -> Library:
    folder = tmp_path / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", size, (40 + index * 30, 90, 140)).save(
            folder / f"2026-09-0{index + 1}_101010.jpg"
        )
    return Library(root=tmp_path)


def open_detail(library: Library, entry_index: int = 0):
    page = FakePage()
    instance = app_module.ImageLibraryApp(page, library=library, auto_scan=False)
    entry = library.all_entries()[entry_index]
    instance.show_detail(entry)
    return instance, entry


def finish(instance, library: Library) -> None:
    instance.thumbs.stop()
    library.close()


def wheel(x: float, y: float, delta: float) -> ft.ScrollEvent:
    """حدث عجلة بالشكل الذي يسلّمه flet فعلاً: scroll_delta وlocal_position.

    الاختبار القديم كان يخترع ``scroll_delta_y`` و``local_x``، وليست على الحدث
    إطلاقاً: مرّ الاختبار والعجلة لا تفعل شيئاً في البرنامج.
    """
    return ft.ScrollEvent(
        name="scroll",
        control=None,
        data="",
        local_position=ft.Offset(x=x, y=y),
        global_position=ft.Offset(x=x, y=y),
        scroll_delta=ft.Offset(x=0.0, y=delta),
    )


def test_the_photo_starts_filling_its_window(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        width, height = instance._fit_size
        assert instance.detail_image.width == width
        assert instance.detail_image.height == height
        # الصورة عند 1x في وسط الإطار، والإطار هو مساحة المعاينة كلها لا حجم
        # الصورة: إطار بحجم الصورة هو ما كان يجعل التكبير ينمو في صندوق ثابت.
        assert instance._offset == instance._centred_offset()
        assert instance.detail_zoom_label.value == "×1"
        assert instance.detail_stack.width == instance._viewport[0] > width, (
            "الإطار بحجم الصورة، فالتكبير ينمو داخل صندوق ثابت"
        )
        assert instance.detail_stack.height == instance._viewport[1]
    finally:
        finish(instance, library)


def test_zoom_holds_what_is_under_the_pointer(tmp_path: Path, monkeypatch) -> None:
    """الزر يكبّر حول المؤشر، لا حول مركز الصورة."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        width, height = instance._fit_size
        instance._detail_pointer = (width * 0.3, height * 0.35)
        under = instance._image_point(*instance._detail_pointer)
        before = instance._screen_point(*under)
        instance._detail_zoom_in()
        after = instance._screen_point(*under)
        assert abs(before[0] - after[0]) < 1e-6, (before, after)
        assert abs(before[1] - after[1]) < 1e-6, (before, after)
        assert instance._zoom > 1.0
    finally:
        finish(instance, library)


def test_the_image_on_screen_follows_the_zoom(tmp_path: Path, monkeypatch) -> None:
    """التحكّم المزروع: لو تغيّرت الحالة ولم يُرسم، بقيت الصورة بحجم 1x."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        one_x = instance.detail_image.width
        instance._detail_zoom_in()
        expected_width, expected_height = instance._image_screen_size()
        assert instance.detail_image.width == expected_width > one_x
        assert instance.detail_image.height == expected_height
        assert instance.detail_zoom_label.value == "×1.25"
        assert instance.detail_zoom_hint.value != ""
    finally:
        finish(instance, library)


def test_panning_moves_the_photo_and_never_shows_a_gap(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._zoom_to(4.0)
        before = list(instance._offset)
        instance._detail_pan_start(
            SimpleNamespace(local_position=SimpleNamespace(x=300, y=200))
        )
        instance._detail_pan_update(
            SimpleNamespace(local_position=SimpleNamespace(x=100, y=60))
        )
        instance._detail_pan_end(None)
        width, height = instance._image_screen_size()
        # الصورة تتحرك بمقدار السحب نفسه: -200 و-140 بكسل من موضعها المكبَّر
        assert instance._offset[0] == before[0] - 200
        assert instance._offset[1] == before[1] - 140
        view_width, view_height = instance._fit_size
        assert view_width - width - 0.001 <= instance._offset[0] <= 0.001
        assert view_height - height - 0.001 <= instance._offset[1] <= 0.001
    finally:
        finish(instance, library)


def test_panning_at_one_x_does_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        before = list(instance._offset)
        instance._detail_pan_start(
            SimpleNamespace(local_position=SimpleNamespace(x=300, y=200))
        )
        instance._detail_pan_update(
            SimpleNamespace(local_position=SimpleNamespace(x=10, y=10))
        )
        assert instance._offset == before, "عند 1x السحب لا يحرّك الصورة"
    finally:
        finish(instance, library)


def test_the_wheel_zooms_around_the_pointer(tmp_path: Path, monkeypatch) -> None:
    """العجلة الحقيقية: حدث flet فيه scroll_delta وlocal_position."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        point = instance._screen_point(0.3, 0.35)
        under = instance._image_point(*point)
        instance._detail_scroll(wheel(point[0], point[1], -1.0))
        assert instance._zoom > 1.0
        after = instance._screen_point(*under)
        assert abs(after[0] - point[0]) < 1e-6, (point, after)
        assert abs(after[1] - point[1]) < 1e-6, (point, after)
        zoomed_in = instance._zoom
        instance._detail_scroll(wheel(point[0], point[1], 1.0))
        assert instance._zoom < zoomed_in
    finally:
        finish(instance, library)


def test_a_measured_area_resizes_the_frame_and_keeps_the_zoom(
    tmp_path: Path, monkeypatch
) -> None:
    """المساحة الحقيقية تصل بعد الرسم: الإطار يكبر معها والتكبير لا يُصفّر."""
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._detail_zoom_in()
        kept = instance._zoom
        instance._detail_area_changed(SimpleNamespace(width=1200, height=700))
        inset = 2 * instance.DETAIL_PADDING
        assert instance._viewport == (1200 - inset, 700 - inset)
        assert instance.detail_stack.width == 1200 - inset
        assert instance.detail_stack.height == 700 - inset
        assert instance._zoom == kept, "تغيير حجم النافذة صفّر التكبير"
        assert instance._fit_size[0] <= instance._viewport[0]
        assert instance._fit_size[1] <= instance._viewport[1]
        assert instance.detail_image.width == instance._image_screen_size()[0]
    finally:
        finish(instance, library)


def test_the_whole_photo_comes_back_with_one_press(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, _entry = open_detail(library)
    try:
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        instance._detail_zoom_fit()
        assert instance._zoom == 1.0
        assert instance._offset == instance._centred_offset()
        assert instance.detail_image.width == instance._fit_size[0]
        assert instance.detail_zoom_hint.value == ""
    finally:
        finish(instance, library)


def test_another_photo_starts_at_one_x_but_the_same_photo_keeps_its_zoom(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(2, tmp_path)
    instance, first = open_detail(library)
    try:
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        kept = instance._zoom
        # المعاينة الكاملة تصل فتُعاد الشاشة على الصورة نفسها: التكبير يبقى
        instance.show_detail(first)
        assert instance._zoom == kept
        second = library.all_entries()[1]
        instance.show_detail(second)
        assert instance._zoom == 1.0
        assert instance._offset == instance._centred_offset()
    finally:
        finish(instance, library)


def test_a_preview_that_arrives_at_one_x_recentres(tmp_path: Path, monkeypatch) -> None:
    """المعاينة الكاملة تصل أكبر من المصغّرة: الصورة عند 1x تبقى في المركز.

    كان الفرع الذي يحفظ الموضع لمن كبّر يعمل لكل صورة، فصورة عند 1x لم يمسّها
    أحد تُثبَّت على مركز حجمها القديم بعد أن كبر الحجم، فتبقى خارج المركز.
    وهذا سباق في انتظار المعاينة لا في حساب الإزاحة: ظهر في بوابة ويندوز مرة
    في تشغيلين، والفرق [390, 0] مقابل [286, 0].
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path)
    instance, entry = open_detail(library)
    # لا خيط مصغّرات يلمس الملفات أثناء القياس: قيس (07:24، بوابة ويندوز) أن
    # قراءة مقاس المعاينة قد تفشل مرة فترجع (0، 0)، فيُقصّ الإزاحة إلى الصفر
    # ويُقرأ ذلك عيباً في الحساب لا في توقيت القراءة.
    instance.thumbs.stop()
    try:
        fit = library.ensure_fit_thumbnail(entry)
        assert fit is not None
        assert instance._detail_natural[0] > 0, (
            f"قُرئ مقاس المعاينة {instance._detail_natural}: قراءة فاشلة تُخفي "
            "السبب في إزاحة مقصوصة"
        )
        # الوصول: نفس الصورة، معاينة أكبر، ولا تكبير ولا سحب.
        assert instance._zoom == 1.0
        instance._detail_viewport(entry, str(fit))
        assert instance._offset == instance._centred_offset()
    finally:
        finish(instance, library)


def test_a_preview_that_arrives_keeps_a_zoomed_place(tmp_path: Path, monkeypatch) -> None:
    """ضبط مقابل: من كبّر أو سحب لا يُعاد إلى المركز حين تصل المعاينة.

    الصورة هنا **أصغر من النافذة** عند التكبير المقيس، وهذا مقصود: حين تكون
    الصورة أكبر من النافذة فالتقييد يصفّر الإزاحة الأفقية الموجبة بحقّ (لا
    فراغ داخل الإطار)، وكان الاختبار يقيس ذلك أحياناً وأحياناً لا، لأن مصدر
    المعاينة الأولى يختلف: ``show_detail`` يعرض المصغّرة المؤقتة إن لم تكن
    المعاينة مبنية، والمعاينة الكاملة إن كانت. فكان السقوط في ويندوز
    ([0.0, -92.8125] بدل [137.5, -92.8125]) يعتمد على ما إذا كانت قراءة مقاس
    المعاينة الثانية قد رأت صورة أكبر — وهو تقييد صحيح لا عيب في الحساب.
    فالحالة المقيسة هنا: التكبير والسحب يُحفظان بلا تقييد، والشرط مُعلَن
    ومقيس أدناه بدل أن يُفترض.
    """
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    library = library_with(1, tmp_path, size=(400, 250))
    instance, entry = open_detail(library)
    # لا خيط مصغّرات يلمس الملفات أثناء القياس — سبب السباق نفسه المشروح في
    # الاختبار الذي قبله، وهذا هو الذي سقط في ويندوز (1 failed / 1270).
    instance.thumbs.stop()
    try:
        fit = library.ensure_fit_thumbnail(entry)
        assert fit is not None
        assert instance._detail_natural[0] > 0, (
            f"قُرئ مقاس المعاينة {instance._detail_natural}: قراءة فاشلة تُخفي "
            "السبب في إزاحة مقصوصة"
        )
        instance._detail_zoom_in()
        instance._detail_zoom_in()
        kept_zoom = instance._zoom
        kept_offset = list(instance._offset)
        assert kept_zoom > 1.0
        # الشّرطان يجعلان الحالة مقيسة لا مفترضة:
        # 1) الصورة أصغر من عرض النافذة، فإزاحة أفقية موجبة مشروعة ولا يقيّدها
        #    الإطار. (الرأسي يقيّد بحقّ: الصورة أطول من النافذة عند التكبير، وهذا
        #    تقييد لا إعادة تمركز، وليس ما يقيسه هذا الاختبار.)
        # 2) مقاس المعاينة الكاملة يساوي المقاس الذي رآه الرسم الأول، فأي مصدر
        #    اختاره ``show_detail`` يُعطي التقييد نفسه.
        screen_width, _screen_height = instance._image_screen_size()
        assert screen_width < instance._viewport[0], (screen_width, instance._viewport)
        assert instance._detail_natural_size(str(fit)) == instance._detail_natural, (
            instance._detail_natural_size(str(fit)),
            instance._detail_natural,
        )

        instance._detail_viewport(entry, str(fit))

        assert instance._zoom == kept_zoom
        assert instance._offset == kept_offset
    finally:
        finish(instance, library)
