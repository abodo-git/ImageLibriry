"""صياغة عربية للأعداد والأحجام: مكان واحد بدل نسخة في كل شاشة."""

from __future__ import annotations


def files_label(count: int) -> str:
    """جمع عربي سليم: ملف واحد، ثلاثة ملفات، أحد عشر ملفاً."""
    if count == 1:
        return "ملف واحد"
    if 2 <= count <= 10:
        return f"{count} ملفات"
    return f"{count} ملفاً"


def size_label(size: int) -> str:
    """حجم مقروء بالعربية: بايت أو كيلوبايت أو ميجابايت."""
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} ميجابايت"
    if size >= 1024:
        return f"{round(size / 1024)} كيلوبايت"
    return f"{size} بايت"
