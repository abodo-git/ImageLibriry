"""كم صورة لا علاقة لها بالصورة المختارة تدخل قائمتها في البحث اللوني.

البحث اللوني يقارن بصمة 4x4 في Lab بحدّ مسافة، والسؤال الذي يهم المستخدم ليس
الحدّ بل نتيجته: كم صورة غريبة تظهر مع الصورة التي يبحث عنها. هذا البرنامج
يقيس ذلك ويطبع جدولاً: لكل حدّ، عدد المصادفات لكل صورة هدف.

    uv run python colour_report.py --root "D:/Photos"
    uv run python colour_report.py --synthetic 10000 --out /tmp/synth

الأرقام تخصّ الصور التي قِيست عليها. مجموعة اصطناعية تعطي حجماً لا حكماً على
مكتبته: لمعرفة رقمه الحقيقي يُشغَّل على مجلده.
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from core import COLOUR_THRESHOLD_DEFAULT, colour_distance, colour_signature, photo_count

PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic"}
REPORT_THRESHOLDS = (4.0, 6.0, 8.0, 10.0, 12.0, 14.0)


def photos_under(root: Path) -> list[Path]:
    return sorted(
        path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in PHOTO_SUFFIXES
    )


def synthetic_families(rng: random.Random, count: int) -> list[tuple[int, int, int]]:
    """عائلات لونية: مكتبة الصور الحقيقية تتجمّع (سماء، عشب، جدران، بشرة).

    صور عشوائية تماماً لا تشبه مكتبة أحد، فتكون النتيجة صفراً كاذباً.
    """
    return [(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(count)]


def synthetic_photo(
    rng: random.Random, anchor: tuple[int, int, int], size: tuple[int, int] = (320, 240)
) -> Image.Image:
    """صورة اصطناعية داخل عائلة لونية: لون أساس، تدرّج، وأشكال."""
    width, height = size

    def near(value: int) -> int:
        return max(0, min(255, value + rng.randrange(-28, 29)))

    base = Image.new("RGB", (width, height), tuple(near(channel) for channel in anchor))
    ramp = Image.linear_gradient("L").rotate(rng.randrange(360)).resize((width, height))
    tint = Image.new("RGB", (width, height), tuple(near(channel) for channel in anchor))
    picture = Image.composite(tint, base, ramp)
    draw = ImageDraw.Draw(picture)
    for _ in range(rng.randrange(0, 4)):
        x0, y0 = rng.randrange(width), rng.randrange(height)
        x1, y1 = x0 + rng.randrange(10, 160), y0 + rng.randrange(10, 120)
        draw.ellipse(
            [x0, y0, x1, y1],
            fill=tuple(near(channel) for channel in anchor),
        )
    return picture


def write_synthetic(
    count: int, out: Path, families: int = 40, size: tuple[int, int] = (320, 240)
) -> int:
    rng = random.Random(20261208)
    anchors = synthetic_families(rng, families)
    out.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        anchor = anchors[rng.randrange(len(anchors))]
        picture = synthetic_photo(rng, anchor, size)
        picture.save(out / f"photo-{index:06d}.jpg", "JPEG", quality=82)
    return count


def signatures_of(paths: list[Path]) -> list[bytes]:
    found: list[bytes] = []
    for path in paths:
        signature = colour_signature(path)
        if signature is not None:
            found.append(signature)
    return found


def measure(signatures: list[bytes], targets: int, thresholds: list[float]) -> dict:
    """لكل حدّ: عدد المصادفات لكل صورة هدف، وأعلى عدد وأوسطه."""
    sample = signatures[:targets]
    report: dict[float, list[int]] = {threshold: [] for threshold in thresholds}
    for target in sample:
        distances = [colour_distance(target, other) for other in signatures if other is not target]
        for threshold in thresholds:
            report[threshold].append(sum(1 for value in distances if value <= threshold))
    return report


def print_distances(signatures: list[bytes], targets: int) -> None:
    """أين يقع الحد من المسافات الفعلية: بلا هذا يبقى الرقم بلا سياق."""
    sample = signatures[:targets]
    values: list[float] = []
    for target in sample:
        values.extend(colour_distance(target, other) for other in signatures if other is not target)
    if not values:
        return
    values.sort()
    pick = lambda part: values[min(len(values) - 1, int(len(values) * part))]  # noqa: E731
    print(
        f"مسافات: أدنى {values[0]:.1f} · 10% {pick(0.10):.1f} · وسيط {pick(0.50):.1f} "
        f"· 90% {pick(0.90):.1f} · أعلى {values[-1]:.1f}"
    )


def print_report(report: dict, total: int, targets: int) -> None:
    print(f"صور مقاسة: {total} · أهداف: {targets}")
    header = (
        f"{'الحد':>6} | {'متوسط':>7} | {'أوسط':>7} | "
        f"{'أعلى':>6} | {'نسبة':>7} | {'عند 100 ألف':>11}"
    )
    print(header)
    print("-" * len(header))
    for threshold, counts in report.items():
        if not counts:
            continue
        mean = statistics.fmean(counts)
        fraction = mean / total if total else 0.0
        print(
            f"{threshold:>6.0f} | {mean:>7.1f} | {statistics.median(counts):>7.0f} | "
            f"{max(counts):>6} | {fraction * 100:>6.2f}% | {fraction * 100000:>11.0f}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="مجلد صور لقياسه")
    parser.add_argument("--synthetic", type=int, default=0, help="عدد صور اصطناعية تُصنع")
    parser.add_argument("--out", type=Path, default=Path("/tmp/colour-synthetic"))
    parser.add_argument("--targets", type=int, default=20)
    parser.add_argument(
        "--families", type=int, default=40, help="عائلات لونية في المجموعة الاصطناعية"
    )
    parser.add_argument("--size", default="320x240", help="مقاس الصور الاصطناعية")
    parser.add_argument(
        "--thresholds",
        default=",".join(f"{value:g}" for value in REPORT_THRESHOLDS),
    )
    args = parser.parse_args(argv)
    thresholds = [float(part) for part in args.thresholds.split(",") if part.strip()]

    if args.synthetic:
        width, height = (int(part) for part in args.size.lower().split("x"))
        written = write_synthetic(args.synthetic, args.out, args.families, (width, height))
        # العدد بالعربية: «1 صورة» و«3 صورة» ليستا عربيتين (نفس قاعدة الشاشة).
        print(f"كُتبت {photo_count(written)} اصطناعية في {args.out}")
        root = args.out
    elif args.root:
        root = args.root
    else:
        parser.error("مرّر --root أو --synthetic")
        return 2

    paths = photos_under(root)
    if not paths:
        print(f"لا صور في {root}")
        return 1
    signatures = signatures_of(paths)
    print(
        f"بصمات: {len(signatures)} من {photo_count(len(paths))}"
        f" (الحد الحالي {COLOUR_THRESHOLD_DEFAULT:g})"
    )
    print_distances(signatures, min(args.targets, len(signatures)))
    report = measure(signatures, min(args.targets, len(signatures)), thresholds)
    print_report(report, len(signatures), min(args.targets, len(signatures)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
