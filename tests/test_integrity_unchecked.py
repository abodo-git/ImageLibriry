"""تقرير الفرق بين الفهرس والقرص يقول أيضاً ما لم ينظر إليه.

التقرير وُجد ليقول الفرق بين ما يقوله الفهرس وما يقوله القرص. ومجلد لم يُقرأ
يجعل العددين ناقصين، لا خاطئين: صوره ليست «بلا ملف» ولا «سليمة»، وهي الثالث
الذي لا يقوله تقرير بفئتين. وسكوت التقرير عنها يصير عدداً يقرأه المستخدم
كأنه كامل.
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image

import core
from core import Library
from ui.base import integrity_sentence


def make_image(path: Path, color=(10, 20, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)
    return path


def refuse_folder(folder: Path):
    """scandir يرفض سرد مجلد واحد ويعيد الباقي كما هو."""
    real = os.scandir
    hits = {"count": 0}

    def scandir(path):
        if Path(path).resolve() == folder.resolve():
            hits["count"] += 1
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    return scandir, hits


def test_a_folder_that_cannot_be_read_is_the_third_case_not_a_missing_file(
    tmp_path: Path, monkeypatch
) -> None:
    make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    make_image(tmp_path / "Data" / "b" / "2026-01-02_101010.jpg", (90, 10, 10))
    library = Library(root=tmp_path)
    assert library.count("ok") == 2

    scandir, hits = refuse_folder(tmp_path / "Data" / "a")
    monkeypatch.setattr(core.os, "scandir", scandir)
    report = library.integrity_report()

    assert hits["count"] == 1, hits
    assert report.unreadable == ["a"], report.unreadable
    # الصورة داخل المجلد الذي لم يُقرأ: لا «بلا ملف» ولا «سليمة».
    assert report.unchecked == ["a/2026-01-01_101010.jpg"], report.unchecked
    assert report.missing == [], "قيل «بلا ملف» عن صورة لم يُنظر إليها"
    assert report.partial is True
    assert report.clean is False, "منطقة لم تُقرأ ليست اتفاقاً"

    sentence = integrity_sentence(report)
    # الكلمات: التعذّر أولاً، والأعداد أقلّ من الحقيقة، والثالث مسمّى.
    assert "تعذّر فحص موضع واحد من المكتبة" in sentence, sentence
    assert "أقلّ من الحقيقة" in sentence, sentence
    assert "داخل موضع لم يُفحص" in sentence, sentence
    assert "بلا ملف" not in sentence.split("داخل موضع")[0], sentence
    library.close()


def test_a_file_that_is_really_gone_is_still_missing(tmp_path: Path) -> None:
    """الاختفاء الحقيقي يبقى «بلا ملف»: لا يُخلط بعدم الفحص."""
    path = make_image(tmp_path / "Data" / "a" / "2026-01-01_101010.jpg")
    library = Library(root=tmp_path)
    assert library.count("ok") == 1
    path.unlink()

    report = library.integrity_report()

    assert report.missing == ["a/2026-01-01_101010.jpg"], report.missing
    assert report.unchecked == []
    assert report.unreadable == []
    assert report.partial is False
    sentence = integrity_sentence(report)
    assert "بلا ملف" in sentence, sentence
    assert "لم يُفحص" not in sentence, sentence
    library.close()
