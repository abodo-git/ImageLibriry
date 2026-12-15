"""النسيان لا يترك ملفاً مشتقاً بلا صفّ.

المصغرة والبطاقة والمصغرة الكاملة ثلاثة ملفات تُبنى للمصغرة الواحدة. والنسيان
يحذف الصفّ، فإن تركها بقيت بلا صفّ أصلاً — فلا طريق للمستخدم إلى حذفها. وهو
العطل نفسه الذي أُصلح في الحذف النهائي.

وكان في الملف فحصان آخران: للإخفاء (``remove``، حُذف في القرار 60) وللنسيان
(``forget``، حُذف في القرار 64) — وكلاهما مسار لا يناديه البرنامج، فحُذف
فحصه معه بدل أن يبقى يقيس كودًا ميتًا.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core import Library


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "lib"
    root.mkdir()
    lib = Library(root=root, scan_now=False)
    for name in ("p.jpg", "q.jpg"):
        folder = lib.data_dir / "a"
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (800, 600), (30, 90, 160)).save(folder / name, quality=92)
    lib.scan()
    for entry in lib.all_entries():
        lib.ensure_thumbnail(entry)
        lib.ensure_fit_thumbnail(entry)
    yield lib
    lib.close()


def _derived_files(lib: Library, rel_path: str) -> list[str]:
    stem = lib.thumbnail_path_for(rel_path).stem
    return sorted(
        path.name for path in lib.thumbs_dir.rglob(f"{stem}*") if path.is_file()
    )


def _entry(lib: Library, name: str):
    return next(e for e in lib.entries.values() if e.path.name == name)
