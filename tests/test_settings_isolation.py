"""إعدادات المستخدم لا تُكتب من تشغيل آلي.

مرة واحدة كُتبت: سكربت قيادة بلا واجهة نادَى «اختر وضع المصغرة»، فحُفظ
الوضع في ملف إعدادات المستخدم الحقيقي، وسقطت خمسة اختبارات لأنها أخذت
المسار المبرَّر. القاعدة: أي تشغيل آلي يوجّه مجلد الإعدادات إلى مكانه هو،
وهذا الاختبار يثبت أن التوجيه يعمل فعلاً.
"""

from __future__ import annotations

import os
from pathlib import Path

import core


def test_the_settings_file_follows_a_redirected_config_home(tmp_path: Path, monkeypatch) -> None:
    if os.name == "nt":  # pragma: no cover - على ويندوز المتغيّر APPDATA
        monkeypatch.setenv("APPDATA", str(tmp_path))
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = core.settings_file()
    assert tmp_path in path.parents, f"الإعدادات خرجت عن المجلد الموجَّه: {path}"


def test_writing_a_setting_under_the_redirect_leaves_the_real_file_alone(
    tmp_path: Path, monkeypatch
) -> None:
    real = core.settings_file()
    if os.name == "nt":  # pragma: no cover
        monkeypatch.setenv("APPDATA", str(tmp_path))
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    before = real.read_text(encoding="utf-8") if real.exists() else None
    core.save_setting("thumbnail_fit", "justified")
    after = real.read_text(encoding="utf-8") if real.exists() else None
    assert before == after, "كتابة تحت مجلد موجَّه غيّرت ملف إعدادات المستخدم"
    assert core.settings_file().parent == tmp_path / core.SETTINGS_APP_NAME
