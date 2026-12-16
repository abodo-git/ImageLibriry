"""أداة قياس اللون تكتب الأعداد بالعربية كما تكتبها الشاشة.

قيس (04:01) في `colour_report.py`: «كُتبت 1 صورة اصطناعية» و«3 صورة» و«بصمات: 1
من 3 صورة». وهي أداة يقرأها إنسان (تشغيلها مكتوب في مستندها)، فالقاعدة نفسها
تنطبق عليها: رقم بجانب مفرد ليس عربياً، وهي قاعدة واحدة في كل نصّ يقرأه صاحب
المكتبة - لا في الشاشة وحدها.
"""

from __future__ import annotations

from pathlib import Path

import colour_report


def test_three_photos_are_counted_as_photos(capsys, tmp_path: Path) -> None:
    assert colour_report.main(["--synthetic", "3", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "كُتبت 3 صور اصطناعية" in out, out
    assert "من 3 صور" in out, out


def test_one_photo_is_one_photo(capsys, tmp_path: Path) -> None:
    assert colour_report.main(["--synthetic", "1", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "كُتبت صورة واحدة اصطناعية" in out, out
    assert "من صورة واحدة" in out, out
    assert "1 صورة" not in out, out
