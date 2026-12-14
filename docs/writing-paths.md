# مسارات الكتابة: ما يجب أن يقيسه اختبار كل مسار

هذا جدول يُقرأ قبل أن يُضاف مسار كتابة جديد، لا بعده.

القاعدة التي وُلد منها: مسار يكتب ادّعاءً عن ملفات المستخدم يجب أن يُقاس على
الشيء الذي يخرج من البرنامج — ملف على القرص، بكسل، أو سطر يقرأه صاحب المكتبة.
وعدّاد في الذاكرة ليس عاقبة: صفّ قد يوجد وملفّه غائب، فيمرّ الاختبار والصور لم
تُنسخ. حدث ذلك فعلًا في مسار الاختيار المتعدد، ونجا لأن اختباره كان يقيس
`count("ok")`.

وليس كل «القيمة فقط» عيبًا. لمُعيِّن مثل `set_angle` القيمة هي المنتج نفسه،
ولا شيء خارجه يُقاس. العيب في المسار الذي يقول «نُسخت ثلاث صور»
ثم يقيس عدّادًا.

## الجدول

| المسار | العاقبة التي يقيسها اختباره | أين |
|---|---|---|
| `add_image` | ملف داخل Data، بايتاته كبايتات المصدر، والأصل باقٍ | `tests/test_claims_match_the_disk.py` |
| `import_folder` | صفوف القرص بعد فشل واحد، وسبب الفشل بالاسم | `tests/test_batch_contract_sites.py` |
| `import_files` | ثلاثة ملفات مختارة = ثلاثة ملفات في Data ببايتاتها | `tests/test_import_files_puts_the_files.py` |
| `.scan` | تغيّر المحتوى يُسقط القصّ والدوران، والتقرير يقول ذلك | `tests/test_a_changed_file_drops_its_edits.py` |
| `make_thumbnail` | المصغّرة موجودة، وفشلها مسجَّل بمسارها | `tests/test_a_changed_file_drops_its_edits.py` |
| `rotate_entry` | الصفوف التي تغيّر ملفها تُسقط الدوران، والسطر يقول | `tests/test_a_changed_file_drops_its_edits.py` |
| `set_angle` | الزاوية محفوظة + بكسل التصدير | `tests/test_change_survives_a_missing_thumbnail.py`، `tests/test_core.py` |
| `set_date` | السطر الذي يقرأه المستخدم يتغيّر، والصورة تخرج من «تاريخ مخمَّن» | `tests/test_set_date_is_read_back.py` |
| `reread_date` | السطر يتغيّر ويقول مصدره: تاريخ من الاسم، أو وقت ملف بساعة غير معلومة، أو لا شيء حين يتعذّر وقت الملف | `tests/test_reread_date_is_read_back.py` |
| `fill_missing_colours` | الجار يُوجد بعد الملء ولم يكن يُوجد قبله، وصورة لها بصمة لا تُفتح، والكاتب الآخر ينتظر بلا سقوط | `tests/test_colour_backfill_is_found.py`، `tests/test_colour_source.py`، `tests/test_colour_backfill_locking.py` |
| `move_to_category` | الملف نفسه انتقل، والقديم غير موجود، والبايتات كما هي | `tests/test_claims_match_the_disk.py` |
| `rename_category` | الملفات وكل صف انتقلا | `tests/test_category_rename_delete.py` |
| `.trash` | الملف غادر مكانه | `tests/test_core.py` |
| `restore_from_trash` | الملف عاد بالاسم نفسه، أو باسم حرّ يُقال حين يكون الاسم محجوزاً في الفهرس | `tests/test_cancel.py`، `tests/test_restore_into_a_remembered_name.py` |
| `.purge` | الملف غير موجود بعد «نهائيًا» | `tests/test_claims_match_the_disk.py` |
| `.remove` | الملف باقٍ والصف مخفي | `tests/test_core.py` |
| `.forget` | الملف باقٍ والصف غير موجود | `tests/test_locked_preview_does_not_block.py` |
| `export_entry` | EXIF محفوظ والاتجاه مُطبَّق في الملف المكتوب، وفشل الكتابة يسمّي المجلد المختار لا مجلد المكتبة، والمجلد المختار لا يُخترع | `tests/test_core.py`، `tests/test_export_failure_names_the_chosen_folder.py` |
| `export_entries` | الأسماء المكتوبة على القرص + الاسم المكرّر في التقرير | `tests/test_batch_export_says_the_new_name.py` |
| `link_duplicates` | الصف انتقل إلى السلة، والبقية سليمة | `tests/test_batch_contract_sites.py` |
| `set_colour_threshold` | القيمة + البصمات لم تُمح + المرشّح يتغيّر بها | `tests/test_threshold_reaches_the_filter.py` |
| `set_colour_grid` | يمسح كل بصمة مرة واحدة، ويرفض الشبكة غير المدعومة | `tests/test_colour_grid_setting.py` |
| `ensure_fit_thumbnail` | القصّ محفوظ رغم فشل المعاينة | `tests/test_change_survives_a_missing_thumbnail.py` |

السطر الذي يقرأه المستخدم من التاريخ (`entry.display_date`) يُقاس وحده في
`tests/test_dates.py`؛ وهو الطرف المقروء من `set_date`، لا مسار كتابة.

## حالة الجرد: مُغلق (2026-12-14)

كل مسار في الجدول له اليوم عاقبة مقيسة، أو سبب مكتوب لكون القيمة هي المنتج.
المسارات التي كانت تقيس قيمة فقط وأُغلقت:

- `import_files`: صار يقيس الملفات على القرص، لا عدّاد الصفوف.
- `set_date`: صار يقيس السطر الذي يقرأه المستخدم وخروجه من «تاريخ مخمَّن».
- `reread_date`: صار يقيس السطر ومصدره في الحالات الثلاث (اسم، وقت ملف، وقت لا يُقرأ).
- `fill_missing_colours`: صار يقيس أن الجار يُوجد بعد الملء، وأن صورة لها بصمة لا تُفتح.

وما يبقى قيمةً بحكم طبيعته: `set_angle` (الزاوية عمود، والبكسل يُقاس في التصدير
لا في الحفظ).

## كيف تضيف مسارًا

1. أضف سطرًا هنا قبل أن تكتب الكود: اسم المسار، والعاقبة التي ستقيسها، والملف.
2. إن لم تجد عاقبة خارج قاعدة البيانات فاكتب «القيمة فقط» صريحًا، وقل لماذا
   القيمة هي المنتج.
3. أعطِ التأكيد ضابطًا سالبًا: أفسد ما يقيسه (٣ ← ٤، أو أعد الشكل القديم) وتأكد
   أنه يسقط. تأكيد لا يسقط حين يُفسد ليس تأكيدًا.
