"""إعادة القراءة من القرص تقول كم صورة قرأت، لا جملة ثابتة.

عند مئة ألف صورة تعني إعادة القراءة قراءة أول 128 كيلوبايت من كل صورة: دقائق.
جملة ثابتة معناها أن الشاشة لا تقول إن العمل يمشي، وهو نفس عيب الظل الرمادي.

والعدد يجب أن يقول ما يعنيه: N صورة قُرئت من M صورة في الفهرس، لا وعداً
بعدد سيكون بعد الانتهاء.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from test_ui_flows import FakePage

from core import Library
from main import ImageLibraryApp


def make_image(path: Path, color: tuple[int, int, int] = (30, 60, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 150), color).save(path, "JPEG", quality=85)
    return path


def test_rescan_reports_each_photo_it_reads(tmp_path: Path) -> None:
    for index in range(3):
        name = f"2026-05-0{index + 1}_101010.jpg"
        make_image(tmp_path / "Data" / "d" / name, (10 * index, 40, 60))
    library = Library(root=tmp_path)
    try:
        seen: list[tuple[int, int, str]] = []
        def record(done: int, total: int, name: str) -> None:
            seen.append((done, total, name))

        library.rescan_from_disk(progress=record)

        assert seen, "لم يُبلّغ عن أي صورة"
        assert seen[-1][:2] == (3, 3), seen[-1]
        assert [done for done, _total, _name in seen] == sorted(done for done, _t, _n in seen)
        assert all(total == 3 for _done, total, _name in seen), seen
    finally:
        library.close()


def test_the_rescan_dialog_names_the_count_and_what_it_counts(tmp_path: Path) -> None:
    for index in range(3):
        name = f"2026-05-0{index + 1}_101010.jpg"
        make_image(tmp_path / "Data" / "d" / name, (10 * index, 40, 60))
    library = Library(root=tmp_path)
    page = FakePage()
    instance = ImageLibraryApp(page, library=library, auto_scan=False)
    try:
        import flet as ft

        status = ft.Text("جارٍ إعادة قراءة كل الصور من القرص…", size=12)
        instance._rescan_now(None, status)
        assert "في الفهرس" in status.value, status.value
        assert "3" in status.value, status.value
    finally:
        instance.thumbs.stop()
        library.close()


def test_stopping_the_rescan_keeps_what_was_read(tmp_path: Path) -> None:
    for index in range(4):
        name = f"2026-05-0{index + 1}_101010.jpg"
        make_image(tmp_path / "Data" / "d" / name, (10 * index, 40, 60))
    library = Library(root=tmp_path)
    try:
        import threading

        stop = threading.Event()
        report = library.rescan_from_disk(
            should_stop=stop.is_set,
            progress=lambda done, _total, _name: stop.set() if done >= 1 else None,
        )
        assert report.cancelled
        assert report.checked >= 1
    finally:
        library.close()
