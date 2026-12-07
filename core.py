"""منطق مكتبة الصور: فحص مجلد Data، البيانات الوصفية، وإنشاء الصور المصغرة."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

BASE_DIR = Path(__file__).resolve().parent

# امتدادات الصور المدعومة
IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
}

# أسماء الأشهر بالإنجليزية كما هي مستخدمة في مجلدات Data (مثال: 07-Dec-2026)
_MONTH_NAMES = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

# يطابق: 2026-12-07_022624 أو 2026-12-07 02-26-24 أو 2026-12-07
_TIMESTAMP_RE = re.compile(
    r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"(?:[ _T](?P<hour>\d{2})[-_.:]?(?P<minute>\d{2})[-_.:]?(?P<second>\d{2}))?"
)

_LRM = "\u200e"  # علامة اتجاه من اليسار لليمين لعرض التواريخ داخل واجهة عربية


# ---------------------------------------------------------------------------
# دوال مساعدة
# ---------------------------------------------------------------------------


def parse_timestamp(value: str) -> datetime | None:
    """يستخرج التاريخ والوقت من اسم ملف أو نص، أو يعيد None."""
    match = _TIMESTAMP_RE.search(value)
    if not match:
        return None
    try:
        return datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            int(match.group("hour") or 0),
            int(match.group("minute") or 0),
            int(match.group("second") or 0),
        )
    except ValueError:
        return None


def parse_datetime_text(value: str) -> datetime | None:
    """يحوّل نصاً أدخله المستخدم إلى تاريخ، بصيغ متسامحة."""
    value = value.strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d_%H%M%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return parse_timestamp(value)


def day_folder(date: datetime) -> str:
    """اسم مجلد اليوم داخل Data، مثال: 07-Dec-2026."""
    return f"{date.day:02d}-{_MONTH_NAMES[date.month - 1]}-{date.year}"


def format_date(date: datetime) -> str:
    """عرض مختصر للتاريخ، مثال: 2026-12-07 · 02:26."""
    return f"{date:%Y-%m-%d} · {date:%H:%M}"


def format_date_ltr(date: datetime) -> str:
    """نفس العرض السابق مع علامات اتجاه حتى يظهر صحيحاً في واجهة عربية."""
    return _LRM + format_date(date) + _LRM


def default_name(path: Path, date: datetime) -> str:
    """اسم مقترح للصورة، مبني على اسم الملف إن احتوى على كلمات مفيدة."""
    stem = path.stem
    if parse_timestamp(stem):
        remainder = _TIMESTAMP_RE.sub("", stem).strip(" _-.")
        if remainder:
            return remainder
        return f"صورة {date:%Y-%m-%d}"
    return stem


# ---------------------------------------------------------------------------
# عنصر صورة
# ---------------------------------------------------------------------------


@dataclass
class Entry:
    """صورة واحدة داخل المكتبة."""

    rel_path: str
    name: str
    date: datetime
    path: Path
    thumb_path: Path | None = None
    crop: list[int] | None = None

    @property
    def display_date(self) -> str:
        return format_date(self.date)

    @property
    def has_thumbnail(self) -> bool:
        return self.thumb_path is not None and self.thumb_path.exists()


# ---------------------------------------------------------------------------
# المكتبة
# ---------------------------------------------------------------------------


class Library:
    """تدير صور مجلد Data وملف البيانات الوصفية library.json."""

    def __init__(self, root: Path = BASE_DIR) -> None:
        self.root = Path(root)
        self.data_dir = self.root / "Data"
        self.thumbs_dir = self.root / "Thumbnails"
        self.preview_dir = self.thumbs_dir / ".preview"
        self.library_file = self.root / "library.json"
        self.entries: dict[str, Entry] = {}
        self.duplicate_groups: list[list[str]] = []
        self.load()
        self.scan()

    # -- التخزين ----------------------------------------------------------

    def load(self) -> None:
        if not self.library_file.exists():
            return
        try:
            raw = json.loads(self.library_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return

        for rel_path, item in (raw.get("items") or {}).items():
            try:
                date = datetime.fromisoformat(str(item["date"]))
            except (KeyError, ValueError):
                continue
            thumb = item.get("thumb")
            self.entries[rel_path] = Entry(
                rel_path=rel_path,
                name=str(item.get("name") or Path(rel_path).stem),
                date=date,
                path=self.data_dir / Path(rel_path),
                thumb_path=self.root / thumb if thumb else None,
                crop=item.get("crop"),
            )

        for group in raw.get("duplicates") or []:
            members = [
                str(path)
                for path in group
                if str(path) in self.entries
            ]
            if len(members) > 1:
                self.duplicate_groups.append(members)

    def save(self) -> None:
        payload = {
            "version": 1,
            "items": {
                rel: {
                    "name": entry.name,
                    "date": entry.date.isoformat(sep=" "),
                    "thumb": (
                        entry.thumb_path.relative_to(self.root).as_posix()
                        if entry.thumb_path is not None
                        else None
                    ),
                    "crop": entry.crop,
                }
                for rel, entry in sorted(self.entries.items())
            },
            "duplicates": self.duplicate_groups,
        }
        self.library_file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.library_file.with_suffix(".json.tmp")
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp.replace(self.library_file)

    # -- الفحص ------------------------------------------------------------

    def scan(self) -> int:
        """يضيف الصور الجديدة الموجودة في Data ويعيد عددها."""
        found: list[Path] = []
        if self.data_dir.exists():
            for path in self.data_dir.rglob("*"):
                if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                    found.append(path)

        changed = False
        added = 0
        seen: set[str] = set()

        for path in found:
            rel_path = path.relative_to(self.data_dir).as_posix()
            seen.add(rel_path)
            if rel_path in self.entries:
                continue

            date = parse_timestamp(path.stem)
            if date is None:
                date = datetime.fromtimestamp(path.stat().st_mtime)
            self.entries[rel_path] = Entry(
                rel_path=rel_path,
                name=default_name(path, date),
                date=date,
                path=path,
            )
            added += 1
            changed = True

        # إزالة العناصر التي حُذفت ملفاتها من خارج البرنامج
        for rel_path in list(self.entries):
            if rel_path not in seen:
                if not (self.data_dir / Path(rel_path)).exists():
                    del self.entries[rel_path]
                    changed = True

        # تنظيف مجموعات التكرار من الصور المحذوفة
        valid = set(self.entries)
        pruned_groups: list[list[str]] = []
        for group in self.duplicate_groups:
            members = [path for path in group if path in valid]
            if len(members) > 1:
                pruned_groups.append(members)
        if pruned_groups != self.duplicate_groups:
            self.duplicate_groups = pruned_groups
            changed = True

        if changed:
            self.save()
        return added

    # -- البحث ------------------------------------------------------------

    def all_entries(self) -> list[Entry]:
        """كل الصور مرتبة من الأحدث إلى الأقدم."""
        return sorted(
            (entry for entry in self.entries.values() if entry.path.exists()),
            key=lambda entry: entry.date,
            reverse=True,
        )

    @staticmethod
    def folder_of(rel_path: str) -> str:
        """مجلد الصورة داخل Data، أو "" إذا كانت في الجذر."""
        parent = Path(rel_path).parent.as_posix()
        return "" if parent == "." else parent

    def in_category(self, entry: Entry, category: str | None) -> bool:
        """هل تنتمي الصورة للتصنيف؟ التصنيف يشمل مجلداته الفرعية."""
        if category is None:
            return True
        folder = self.folder_of(entry.rel_path)
        if category == "":
            return folder == ""
        return folder == category or folder.startswith(category + "/")

    def categories(self) -> list[str]:
        """كل مجلدات Data كتصنيفات، بما فيها الفارغة، والجذر إن احتوى صوراً."""
        categories: set[str] = set()
        if self.data_dir.exists():
            for path in self.data_dir.rglob("*"):
                if not path.is_dir():
                    continue
                relative = path.relative_to(self.data_dir)
                if any(part.startswith(".") for part in relative.parts):
                    continue
                categories.add(relative.as_posix())
        if any(self.folder_of(entry.rel_path) == "" for entry in self.entries.values()):
            categories.add("")
        return sorted(categories, key=lambda value: (value != "", value.lower()))

    def entries_in(self, category: str | None) -> list[Entry]:
        """صور تصنيف معيّن (أو الكل عند None)."""
        return [
            entry
            for entry in self.all_entries()
            if self.in_category(entry, category)
        ]

    def search(self, query: str, category: str | None = None) -> list[Entry]:
        """بحث نصي في الاسم والتاريخ والمسار ضمن تصنيف محدد أو الكل."""
        words = [word for word in query.lower().split() if word]
        entries = self.entries_in(category)
        if not words:
            return entries

        results: list[Entry] = []
        for entry in entries:
            haystack = " ".join(
                (
                    entry.name.lower(),
                    entry.date.strftime("%Y-%m-%d %H:%M:%S").lower(),
                    entry.date.strftime("%Y-%m-%d").lower(),
                    entry.rel_path.lower(),
                )
            )
            if all(word in haystack for word in words):
                results.append(entry)
        return results

    # -- العمليات ---------------------------------------------------------

    def add_image(
        self,
        source: Path,
        name: str,
        date: datetime,
        category: str | None = None,
    ) -> Entry:
        """ينسخ الصورة إلى Data (إن كانت خارجها) ويسجّلها في المكتبة.

        إذا حُدد تصنيف تُوضع الصورة داخله، وإلا تُوضع في مجلد اليوم.
        """
        source = Path(source).resolve()
        data_root = self.data_dir.resolve()

        rel_path: str | None = None
        try:
            rel_path = source.relative_to(data_root).as_posix()
        except ValueError:
            # الصورة خارج Data: ننسخها إلى التصنيف المطلوب أو مجلد اليوم
            if category is not None:
                target_dir = (
                    self.data_dir / Path(category)
                    if category.strip("/")
                    else self.data_dir
                )
            else:
                target_dir = self.data_dir / day_folder(date)
            target_dir.mkdir(parents=True, exist_ok=True)
            stem = f"{date:%Y-%m-%d_%H%M%S}"
            extension = source.suffix.lower() or ".jpg"
            destination = target_dir / f"{stem}{extension}"
            counter = 2
            while destination.exists():
                destination = target_dir / f"{stem}_{counter}{extension}"
                counter += 1
            shutil.copy2(source, destination)
            rel_path = destination.relative_to(self.data_dir).as_posix()

        entry = self.entries.get(rel_path)
        clean_name = name.strip() or Path(rel_path).stem
        if entry is None:
            entry = Entry(
                rel_path=rel_path,
                name=clean_name,
                date=date,
                path=self.data_dir / Path(rel_path),
            )
            self.entries[rel_path] = entry
        else:
            entry.name = clean_name
            entry.date = date
        self.save()
        return entry

    def create_category(self, name: str) -> str:
        """ينشئ مجلد تصنيف جديداً داخل Data ويعيد مساره النسبي."""
        clean = name.strip().replace("\\", "/").strip("/")
        parts = [part.strip() for part in clean.split("/") if part.strip()]
        if not parts:
            raise ValueError("اكتب اسماً للتصنيف")
        for part in parts:
            if part in (".", "..") or re.search(r'[<>:"|?*]', part):
                raise ValueError("اسم التصنيف يحتوي على رموز غير مسموحة")
        rel_path = "/".join(parts)
        (self.data_dir / Path(rel_path)).mkdir(parents=True, exist_ok=True)
        return rel_path

    def move_to_category(self, entry: Entry, category: str) -> Entry:
        """ينقل ملف الصورة (ومصغرتها) إلى تصنيف آخر ويحدّث البيانات."""
        category = category.strip("/")
        target_dir = (
            self.data_dir / Path(category) if category else self.data_dir
        )
        target_dir.mkdir(parents=True, exist_ok=True)

        target = target_dir / entry.path.name
        counter = 2
        while target.exists() and target != entry.path:
            target = target_dir / f"{entry.path.stem}_{counter}{entry.path.suffix}"
            counter += 1

        if target == entry.path:
            return entry

        old_rel_path = entry.rel_path
        self._preview_file(entry).unlink(missing_ok=True)
        shutil.move(str(entry.path), str(target))

        new_rel_path = target.relative_to(self.data_dir).as_posix()
        if entry.thumb_path is not None and entry.thumb_path.exists():
            new_thumb = self.thumbs_dir / Path(new_rel_path).with_suffix(".jpg")
            new_thumb.parent.mkdir(parents=True, exist_ok=True)
            if new_thumb != entry.thumb_path:
                shutil.move(str(entry.thumb_path), str(new_thumb))
            entry.thumb_path = new_thumb

        entry.path = target
        entry.rel_path = new_rel_path
        for group in self.duplicate_groups:
            if old_rel_path in group:
                group[group.index(old_rel_path)] = new_rel_path
        self.entries.pop(old_rel_path, None)
        self.entries[new_rel_path] = entry
        self.save()
        return entry

    def rename(self, entry: Entry, name: str) -> None:
        clean_name = name.strip()
        if clean_name:
            entry.name = clean_name
            self.save()

    # -- التكرارات --------------------------------------------------------

    def duplicate_group_of(self, rel_path: str) -> list[str] | None:
        """مجموعة التكرار التي تنتمي إليها الصورة، أو None."""
        for group in self.duplicate_groups:
            if rel_path in group:
                return group
        return None

    def link_duplicates(self, rel_paths: list[str]) -> list[str]:
        """يربط عدة صور في مجموعة تكرار واحدة (دون حذف أي منها)."""
        wanted = list(
            dict.fromkeys(path for path in rel_paths if path in self.entries)
        )
        if len(wanted) < 2:
            raise ValueError("اختر صورتين على الأقل للربط")

        merged: list[str] = []
        remaining: list[list[str]] = []
        for group in self.duplicate_groups:
            if set(wanted).intersection(group):
                merged.extend(group)
            else:
                remaining.append(group)
        merged.extend(wanted)
        merged = list(dict.fromkeys(merged))
        remaining.append(merged)
        self.duplicate_groups = remaining
        self.save()
        return merged

    def unlink_duplicate(self, rel_path: str) -> None:
        """يفصل الصورة عن مجموعة التكرار الخاصة بها."""
        for index, group in enumerate(self.duplicate_groups):
            if rel_path in group:
                group.remove(rel_path)
                if len(group) < 2:
                    self.duplicate_groups.pop(index)
                break
        self.save()

    def without_duplicates(self, entries: list[Entry]) -> list[Entry]:
        """يبقي صورة واحدة فقط من كل مجموعة تكرار."""
        seen: set[frozenset[str]] = set()
        result: list[Entry] = []
        for entry in entries:
            group = self.duplicate_group_of(entry.rel_path)
            if group is None:
                result.append(entry)
                continue
            key = frozenset(group)
            if key in seen:
                continue
            seen.add(key)
            result.append(entry)
        return result

    def remove(self, entry: Entry, delete_file: bool = False) -> None:
        """يحذف الصورة من المكتبة، ويمكنه حذف ملفها الأصلي أيضاً."""
        self.entries.pop(entry.rel_path, None)
        for group in list(self.duplicate_groups):
            if entry.rel_path in group:
                group.remove(entry.rel_path)
                if len(group) < 2:
                    self.duplicate_groups.remove(group)
        if entry.thumb_path is not None and entry.thumb_path.exists():
            entry.thumb_path.unlink(missing_ok=True)
        preview = self._preview_file(entry)
        preview.unlink(missing_ok=True)
        if delete_file:
            entry.path.unlink(missing_ok=True)
        self.save()

    # -- المصغرات ---------------------------------------------------------

    def _preview_file(self, entry: Entry) -> Path:
        key = hashlib.md5(entry.rel_path.encode("utf-8")).hexdigest()[:12]
        return self.preview_dir / f"{key}.png"

    def preview_path(self, entry: Entry, max_side: int = 1600) -> Path:
        """نسخة معاينة مصحّحة الاتجاه تُستخدم في شاشة القص."""
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        output = self._preview_file(entry)
        try:
            source_mtime = entry.path.stat().st_mtime
        except OSError:
            source_mtime = 0
        if (
            output.exists()
            and output.stat().st_mtime >= source_mtime
            and output.stat().st_size > 0
        ):
            return output

        with Image.open(entry.path) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((max_side, max_side))
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA")
            image.save(output, "PNG")
        return output

    def make_thumbnail(
        self, entry: Entry, box: tuple[float, float, float, float], max_side: int = 600
    ) -> Path:
        """يقص الصورة وفق نسب (0..1) ويحفظ المصغرة، ويعيد مسارها."""
        left, top, right, bottom = box
        left, right = sorted((max(0.0, min(1.0, left)), max(0.0, min(1.0, right))))
        top, bottom = sorted((max(0.0, min(1.0, top)), max(0.0, min(1.0, bottom))))

        with Image.open(entry.path) as image:
            image = ImageOps.exif_transpose(image)
            width, height = image.size
            pixels = (
                round(left * width),
                round(top * height),
                round(right * width),
                round(bottom * height),
            )
            if pixels[2] - pixels[0] < 4 or pixels[3] - pixels[1] < 4:
                raise ValueError("المنطقة المحددة صغيرة جداً")

            cropped = image.crop(pixels)
            cropped.thumbnail((max_side, max_side))

            # تحويل الصورة إلى RGB للسماح بحفظها بصيغة JPEG
            if cropped.mode in ("RGBA", "LA", "P"):
                cropped = cropped.convert("RGBA")
                background = Image.new("RGB", cropped.size, (255, 255, 255))
                background.paste(cropped, mask=cropped.getchannel("A"))
                cropped = background
            else:
                cropped = cropped.convert("RGB")

            output = self.thumbs_dir / Path(entry.rel_path).with_suffix(".jpg")
            output.parent.mkdir(parents=True, exist_ok=True)
            cropped.save(output, "JPEG", quality=88, optimize=True)

        entry.thumb_path = output
        entry.crop = list(pixels)
        self.save()
        return output
