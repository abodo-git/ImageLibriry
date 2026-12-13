"""رقم النسخة من مصدر واحد: الوسم، ولا رقم مكتوب بيد في مكانين.

كان الرقم مكتوباً بيد في مكانين (0.1.39 في version.py و0.1.46 في core.py)،
فبُني منهما سجلّ يقول رقماً ليس رقم النشرة. والبناء بلا وسم لا يدّعي رقم إصدار.
"""

from __future__ import annotations

import importlib
import re
import sys

import core
import version


def test_the_app_version_is_the_one_place(tmp_path, monkeypatch) -> None:
    assert core.APP_VERSION == version.VERSION


def test_a_build_without_a_tag_does_not_claim_a_release_number(monkeypatch) -> None:
    monkeypatch.delenv("IMAGE_LIBRARY_VERSION", raising=False)
    monkeypatch.setitem(sys.modules, "version_build", None)
    reloaded = importlib.reload(version)
    try:
        assert not re.fullmatch(r"v?\d+\.\d+\.\d+", reloaded.VERSION), reloaded.VERSION
        assert "dev" in reloaded.VERSION, reloaded.VERSION
    finally:
        monkeypatch.undo()
        importlib.reload(version)


def test_the_build_number_wins_when_it_is_written(monkeypatch) -> None:
    module = type(sys)("version_build")
    module.VERSION = "9.9.9"
    monkeypatch.setitem(sys.modules, "version_build", module)
    reloaded = importlib.reload(version)
    try:
        assert reloaded.VERSION == "9.9.9"
    finally:
        monkeypatch.undo()
        importlib.reload(version)
