"""فحص أن قارئ HEIC محمّل داخل البرنامج المجمّع، لا في تشغيل من المصدر.

PyInstaller لا يعرف pillow_heif من نفسه: الحزمة تضع ملفها المترجم وملفات DLL
التي تحتاجها (libheif، libde265، libstdc++، libwinpthread) في جذر site-packages
لا داخل الحزمة، ولا يوجد hook لها في الحزمة ولا في pyinstaller-hooks-contrib،
فيتثبّت الاعتماد ثم يعجز الملف التنفيذي عن تحميله. والتشغيل من المصدر ينجح دائماً،
فلا يقول شيئاً عن النسخة المجمّعة؛ ولهذا يُشغَّل هذا الفحص من داخل الملف التنفيذي.

النافذة مبنية بلا console، فالناتج يُكتب إلى ملف يعطيه سطر الـworkflow، ورمز
الخروج يقول النتيجة: صفر نجح، واحد فشل.
"""

from __future__ import annotations

from pathlib import Path


def run(argv: list[str]) -> int:
    """يكتب نتيجة تحميل قارئ HEIC إلى ملف ويعيد رمز الخروج."""
    report = Path(argv[2]) if len(argv) > 2 else Path.cwd() / "heic-check.txt"
    lines: list[str] = []
    ok = False
    try:
        import pillow_heif

        lines.append(f"pillow_heif {getattr(pillow_heif, '__version__', '?')} imported")
        pillow_heif.register_heif_opener()
        lines.append("register_heif_opener() done")
        try:
            lines.append(f"libheif {pillow_heif.libheif_version()}")
        except Exception as exc:  # noqa: BLE001 - يُقال ما حدث بدل إخفائه
            lines.append(f"libheif version unreadable: {exc!r}")
        ok = True
    except Exception as exc:  # noqa: BLE001 - الفشل نفسه هو الخبر
        lines.append(f"HEIC reader failed to load: {exc!r}")
    lines.append("result: loaded" if ok else "result: NOT loaded")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)
    return 0 if ok else 1
