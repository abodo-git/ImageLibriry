"""صياغة عربية للأعداد والأحجام: مكان واحد بدل نسخة في كل شاشة."""

from __future__ import annotations

from core import date_source_note, file_count, format_date_ltr, is_guessed_date_source

# جنس المعدود هو الذي يحدد صيغة الفعل قبله: «صورة» و«مجموعة» و«نتيجة» مؤنثة،
# و«ملف» و«مجلد» مذكران. رسالة تكتب فعلها بيدها تخطئ في أحد الجنسين، فالفعل
# يُطلب من هنا، والفحص في tests/test_arabic_counts.py يمشي على كل نص فيه عدد.
NOUN_GENDER = {
    "photo": "f",
    "group": "f",
    "result": "f",
    "preview": "f",
    "file": "m",
    "folder": "m",
}

# دالة العدّ ← المعدود الذي تعدّه. الفحص يقرأ الجنس من هذه الخريطة بدل أن
# يعرف كل دالة على حدة، فرسالة تعدّ المجلدات تُفحص بجنس المجلد لا بجنس الصورة.
COUNT_NOUN = {
    "photo_count": "photo",
    "group_count": "group",
    "result_count": "result",
    "preview_count": "preview",
    "file_count": "file",
}

# الأفعال كما تُكتب في الرسائل، بجنسها. فعل جديد يُضاف هنا وإلا مرّ الفحص عنه.
VERB_GENDER = {
    "نُقل": "m",
    "نُقلت": "f",
    "حُذف": "m",
    "حُذفت": "f",
    "سيُحذف": "m",
    "ستُحذف": "f",
    "بقي": "m",
    "بقيت": "f",
    "أُضيف": "m",
    "أُضيفت": "f",
    "صُدّر": "m",
    "صُدّرت": "f",
    "تعذّر": "m",
    "تعذّرت": "f",
    "اختفى": "m",
    "اختفت": "f",
    "تُخطّي": "m",
    "تُخطّيت": "f",
    "أُعيد": "m",
    "أُعيدت": "f",
    "استُعيد": "m",
    "استُعيدت": "f",
    "تم": "m",
    "تمت": "f",
}


def verb_for(noun: str, verb: str) -> str:
    """الفعل بلفظ جنس المعدود: نُقلت صورتان، وحُذف ملفان.

    ``verb`` فعل بلفظ المذكر، والمؤنث يأخذ تاء التأنيث في آخره.
    """
    gender = NOUN_GENDER.get(noun)
    if gender is None:
        raise KeyError(f"معدود بلا جنس معروف: {noun}")
    return f"{verb}ت" if gender == "f" else verb


def photo_verb(verb: str) -> str:
    """«صورة» مؤنثة دائماً، فأفعالها مؤنثة: نُقلت صورتان، لا نُقل صورتان."""
    return verb_for("photo", verb)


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


# علامة التاريخ المخمَّن على البطاقة. البطاقة تعرض تاريخاً واحداً، ومن يقرأه
# يحسبه تاريخ الصورة؛ وتاريخٌ جاء من وقت تعديل الملف أو من لا شيء ليس تاريخ
# الصورة. العلامة تقول ذلك بلا كلمة طويلة، والتلميح يقول من أين جاء.
GUESSED_DATE_MARK = "≈"


def card_date(entry) -> tuple[str, str]:
    """تاريخ البطاقة ونصّ تلميحه: مخمَّن يُعلَّم، ومعروف يُقال مصدره."""
    shown = format_date_ltr(entry.date, entry.time_known)
    source = getattr(entry, "date_source", None)
    if is_guessed_date_source(source):
        return f"{GUESSED_DATE_MARK} {shown}", date_source_note(source)
    return shown, date_source_note(source)
