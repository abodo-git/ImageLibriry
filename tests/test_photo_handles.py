"""قراءة صورة لا تمنع المستخدم من حذفها أو نقلها من خارج التطبيق.

على ويندوز يفتح CPython الملف عبر دالة وقت التشغيل، ومفردات المشاركة فيها
قراءة وكتابة فقط ولا تعرف مشاركة الحذف، فما دامت الصورة مفتوحة يفشل حذفها أو
نقلها من المستكشف (WinError 32). الصورة تُقرأ 24 ملّي ثانية لكل مصغرة، وفي
طابور أول تشغيل تبقى صورة ما مفتوحةً معظم الوقت: فيرى المستخدم «التطبيق لا
يتركني أحذف صورتي» بلا سبب ظاهر ولا نمط.

الاختبار الأول قاعدة على الشيفرة (يعمل على كل نظام): لا يفتح فك ترميز مسار
صورة من المستخدم مباشرةً، بل يمرّ من الباب الواحد ``open_photo``. والثاني
يثبت السلوك نفسه على ويندوز: النقل والحذف من خارج التطبيق أثناء القراءة.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from PIL import Image

from core import open_photo

SOURCE_DIR = Path(__file__).resolve().parent.parent
SCANNED = ["core.py", "main.py", "ui/crop.py", "ui/detail.py", "ui/library.py", "ui/add.py"]

# المسارات التي يملكها التطبيق (معايناته ومصغراته) ليست صور المستخدم
OWNED = {"preview", "thumb", "handle", "buffer", "card"}


def test_no_decode_opens_a_user_photo_path_directly() -> None:
    offenders: list[str] = []
    for name in SCANNED:
        path = SOURCE_DIR / name
        if not path.exists():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in re.finditer(r"Image\.open\(([^)]*)\)", line):
                argument = match.group(1).strip()
                if argument.endswith(".path") or argument == "source":
                    offenders.append(f"{name}:{number}: Image.open({argument})")
    assert not offenders, "فك ترميز يفتح مسار صورة مباشرةً بدل open_photo: " + "; ".join(offenders)


@pytest.mark.skipif(os.name != "nt", reason="مشاركة الحذف سلوك ويندوز، ولا يقاس على غيره")
def test_a_photo_stays_deletable_while_the_app_reads_it(tmp_path: Path) -> None:
    """النقل والحذف من خارج التطبيق أثناء قراءة جارية: ينجح بعد الإصلاح."""
    photo = tmp_path / "2026-05-01_101010.jpg"
    Image.new("RGB", (400, 300), (20, 40, 60)).save(photo, "JPEG", quality=90)

    # أولاً السبب نفسه: الفتح العادي يمنع النقل، وهذا ما كان يحدث للصورة
    with open(photo, "rb") as plain:
        assert plain.read(8)
        with pytest.raises(PermissionError):
            photo.rename(tmp_path / "ممنوع.jpg")

    # ثم الباب الواحد: القراءة جارية، والمستخدم ينقل الصورة ثم يحذفها
    with open_photo(photo) as handle:
        assert handle.read(8)
        moved = tmp_path / "اسم جديد.jpg"
        photo.rename(moved)
        moved.unlink()
    assert not photo.exists() and not (tmp_path / "اسم جديد.jpg").exists()
