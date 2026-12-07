"""صياغة عربية للأعداد والأحجام: مكان واحد بدل نسخة في كل شاشة."""

from __future__ import annotations

from core import file_count


def files_label(count: int) -> str:
    """جمع عربي سليم: ملف واحد، ملفان، ثلاثة ملفات، أحد عشر ملفاً."""
    return file_count(count)


def size_label(size: int) -> str:
    """حجم مقروء بالعربية: بايت أو كيلوبايت أو ميجابايت.

    الوحدة معدودة أيضاً، فلها صيغة المفرد: "بايت واحد" لا "1 بايت".
    """
    if size >= 1024 * 1024:
        value = size / (1024 * 1024)
        if round(value, 1) == 1:
            return "ميجابايت واحد"
        return f"{value:.1f} ميجابايت"
    if size >= 1024:
        kilobytes = round(size / 1024)
        if kilobytes == 1:
            return "كيلوبايت واحد"
        return f"{kilobytes} كيلوبايت"
    if size == 1:
        return "بايت واحد"
    return f"{size} بايت"
