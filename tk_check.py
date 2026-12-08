"""فحص أن tkinter محمّل داخل البرنامج المجمّع: الالتقاط يعتمد عليه.

يُنشئ مفسّر Tcl بلا نافذة (لا شاشة على آلة البناء)، ويستورد المحدِّد نفسه.
الناتج في ملف، ورمز الخروج صفر نجح وواحد فشل، كفحص HEIC.
"""

from __future__ import annotations

from pathlib import Path


def run(argv: list[str]) -> int:
    report = Path(argv[2]) if len(argv) > 2 else Path.cwd() / "tk-check.txt"
    lines: list[str] = []
    ok = False
    try:
        import tkinter

        interpreter = tkinter.Tcl()
        lines.append(f"tkinter {tkinter.TkVersion} tcl {interpreter.eval('info patchlevel')}")
        import selector

        lines.append(f"selector imported, alpha={selector.ALPHA}")
        ok = True
    except Exception as exc:  # noqa: BLE001 - الفشل نفسه هو الخبر
        lines.append(f"tkinter failed to load: {exc!r}")
    lines.append("result: loaded" if ok else "result: NOT loaded")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)
    return 0 if ok else 1
