"""كل اختبار يعمل في مجلد إعدادات خاص به، لا في مجلد المستخدم.

بلا هذا، اختبار ينادي ``save_setting`` يكتب ملف إعدادات المستخدم الحقيقي،
فيتغيّر سلوك اختبار يعمل بعده: حدث فعلاً أن بقي ``library_root`` يشير إلى
مجلد اختبار مؤقت، فسقطت اختبارات الشبكة في تشغيل تالٍ، وسقط معها دفع.

المتغيّر يُضبط هنا قبل استيراد أي اختبار، فحتى الاختبار الذي ينسى التوجيه
يكتب في مجلد مؤقت.
"""

from __future__ import annotations

import os
import tempfile

# وسجل الفشل مثله: بلا توجيه يكتب كل اختبار ينادي ``failure_text`` في سجل
# صاحب المكتبة الحقيقي.
os.environ.setdefault(
    "IMAGELIBRARY_FAILURE_LOG",
    os.path.join(tempfile.mkdtemp(prefix="imagelib-tests-"), "failures.log"),
)

if os.name == "nt":  # pragma: no cover - على ويندوز المجلد من APPDATA
    os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="imagelib-tests-"))
else:
    os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="imagelib-tests-"))
