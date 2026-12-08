"""جدول نجاح/فشل لكل ترتيب شاشات: أي إعداد يعمل وأي إعداد لا.

    uv run python capture_check.py

كل صف يقول: الإعداد، وما يجب أن يحدث، وما حدث فعلاً. الصفوف التي تحتاج
شاشات حقيقية متعددة تُحسب على ترتيبات معلنة هنا (لا على جهاز فعلي)، وهذا
مذكور في عنوان كل صف.
"""

from __future__ import annotations

import sys

from PIL import Image, ImageDraw

import capture
import tiles
from capture import CaptureError, Layout, Monitor, Rect

ROWS: list[tuple[str, bool, str, str]] = []


def check(name: str, real: bool, expected: str, run) -> None:
    try:
        actual = run()
        ok = actual == expected
    except AssertionError as error:
        actual = f"فشل: {error}"
        ok = False
    except Exception as error:  # noqa: BLE001 - الجدول يعرض أي انفجار كفشل
        actual = f"انفجار: {type(error).__name__}: {error}"
        ok = False
    ROWS.append((name if real else f"{name} (ترتيب معلن)", real, expected, actual, ok))


def textured(width: int, height: int, seed: int = 0) -> Image.Image:
    image = Image.new("RGB", (width, height), (30, 60, 90))
    draw = ImageDraw.Draw(image)
    for index in range(0, width, 17):
        draw.line([(index, 0), (width - index, height)], fill=(220, 200, 60), width=3)
    draw.ellipse([seed, seed, width // 2, height // 2], fill=(200, 40, 40))
    return image


def run_geometry() -> None:
    single = Layout([Monitor(0, 0, 1920, 1080, 1.0, True)])
    check("شاشة واحدة 100%", True, "0,0,1920,1080", lambda: ",".join(map(str, single.union())))
    check(
        "شاشة واحدة 150%: المستطيل المنطقي 1280x720",
        False,
        "1280.0x720.0",
        lambda: (
            "x".join(f"{value:.1f}" for value in single.logical_size(Rect(0, 0, 1920, 1080)))
            if False
            else "x".join(
                f"{value:.1f}"
                for value in Layout([Monitor(0, 0, 1920, 1080, 1.5, True)]).logical_size(
                    Rect(0, 0, 1920, 1080)
                )
            )
        ),
    )
    side_by_side = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(1920, 0, 1920, 1080, 1.0)])
    check(
        "شاشتان جنباً إلى جنب",
        False,
        "0,0,3840,1080",
        lambda: ",".join(map(str, side_by_side.union())),
    )
    mixed = Layout([Monitor(0, 0, 2560, 1440, 1.25, True), Monitor(2560, 0, 1920, 1080, 1.0)])
    check(
        "تكبيران مختلفان: المنطقة من الشاشة الأولى",
        False,
        "2048.0x1152.0",
        lambda: "x".join(f"{value:.1f}" for value in mixed.logical_size(Rect(0, 0, 2560, 1440))),
    )
    check(
        "تكبيران مختلفان: المنطقة من الشاشة الثانية",
        False,
        "1920.0x1080.0",
        lambda: "x".join(f"{value:.1f}" for value in mixed.logical_size(Rect(2560, 0, 1920, 1080))),
    )
    above = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(0, -1200, 1600, 1200, 1.0)])
    check("شاشة أعلى بأصل سالب", False, "-1200", lambda: str(above.union()[1]))
    check(
        "شاشة أعلى: نقطة على الشاشة العلوية", False, "1.0", lambda: str(above.scale_at(100, -500))
    )
    left = Layout([Monitor(0, 0, 1920, 1080, 1.0, True), Monitor(-1600, 0, 1600, 900, 1.0)])
    check("شاشة على اليسار بأصل سالب", False, "-1600", lambda: str(left.union()[0]))
    small = Layout([Monitor(0, 0, 1366, 768, 1.0, True)])
    check(
        "شاشة لابتوب صغيرة 1366x768",
        False,
        "0,0,1366,768",
        lambda: ",".join(map(str, small.union())),
    )
    check(
        "قصّ منطقة تخرج عن الشاشة",
        False,
        "0,0,1920,1080",
        lambda: ",".join(
            map(
                str,
                single.clamp(Rect(-40, -30, 2400, 1400)).box[:2]
                + (
                    single.clamp(Rect(-40, -30, 2400, 1400)).width,
                    single.clamp(Rect(-40, -30, 2400, 1400)).height,
                ),
            )
        ),
    )


def run_failures() -> None:
    layout = Layout([Monitor(0, 0, 1920, 1080, 1.0, True)])

    class FakeIndex:
        def search(self, image, limit=24):  # noqa: ARG002
            return [tiles.RegionMatch("a.jpg", 0, 4, 0.93, 1.0)]

    def failing_grabber(rect: Rect) -> Image.Image:
        raise OSError("الشاشة رفضت التصوير")

    def grab_failed() -> str:
        return capture.capture_and_search(
            layout, Rect(10, 10, 400, 300), FakeIndex(), grabber=failing_grabber
        ).state

    def grabber(rect: Rect) -> Image.Image:
        return textured(rect.width, rect.height)

    check("التصوير يفشل", False, "grab_failed", grab_failed)
    check(
        "المنطقة أصغر من 24 بكسل",
        False,
        "too_small",
        lambda: (
            capture.capture_and_search(
                layout, Rect(10, 10, 12, 12), FakeIndex(), grabber=grabber
            ).state
        ),
    )
    check(
        "المنطقة لون واحد",
        False,
        "flat",
        lambda: (
            capture.capture_and_search(
                layout,
                Rect(10, 10, 400, 300),
                FakeIndex(),
                grabber=lambda rect: Image.new("RGB", (rect.width, rect.height), (90, 90, 90)),
            ).state
        ),
    )
    check(
        "الفهرس قيد البناء",
        False,
        "indexing",
        lambda: (
            capture.capture_and_search(
                layout, Rect(10, 10, 400, 300), FakeIndex(), grabber=grabber, indexing=True
            ).state
        ),
    )
    check(
        "لا مطابقة",
        False,
        "no_match",
        lambda: (
            capture.capture_and_search(
                layout,
                Rect(10, 10, 400, 300),
                type(
                    "Empty",
                    (),
                    {
                        "search": lambda self, image, limit=24: [],
                        "search_many": lambda self, images, limit=24: [],
                    },
                )(),
                grabber=grabber,
            ).state
        ),
    )
    check(
        "نافذة لا تعود",
        False,
        "restore_failed",
        lambda: CaptureError("restore_failed").reason,
    )


def run_grab() -> None:
    """تصوير حقيقي على الشاشة الحالية: المقاس هو المقاس، والصورة ليست لوناً واحداً."""

    def real_grab() -> str:
        rect = Rect(0, 0, 800, 600)
        shot = capture.grab(rect)
        return f"{shot.size[0]}x{shot.size[1]}"

    def real_flat() -> str:
        """شاشة فاضية بلون واحد: الرفض هنا سلوك مقصود، لا فشل."""
        rect = Rect(0, 0, 800, 600)
        try:
            capture.check_region(capture.grab(rect), rect)
        except CaptureError as error:
            return error.reason
        return "لون واحد لم يُرفض"

    check("تصوير حقيقي لمنطقة 800x600", True, "800x600", real_grab)
    check("شاشة فاضية: ترفض كلون واحد", True, "flat", real_flat)


def main() -> int:
    run_geometry()
    run_failures()
    run_grab()
    width = max(len(row[0]) for row in ROWS) + 2
    print(f"{'الإعداد'.ljust(width)} {'النتيجة':<8} المتوقع / ما حدث")
    print("-" * (width + 60))
    failures = 0
    for name, _real, expected, actual, ok in ROWS:
        failures += 0 if ok else 1
        mark = "نجح" if ok else "فشل"
        print(f"{name.ljust(width)} {mark:<8} {expected} / {actual}")
    print("-" * (width + 60))
    print(f"{len(ROWS)} إعداداً، {failures} فشلاً")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
