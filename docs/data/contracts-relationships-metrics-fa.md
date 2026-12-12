# قرارداد داده، روابط و مبنای محاسبات NexusOps

دامنه شامل پنج مجموعهٔ اصلی و سه ساختار مکمل است. قرارداد اجرایی هر طبقه از `get_dataset_profile` و نوع ذخیره‌سازی از `canonical_mapping` خوانده می‌شود. در نسخهٔ آموزشی مصنوعی ۲، `synthetic_validation` و `synthetic_document_id_fields` اولویت دارند. شناسه‌ها در دامنهٔ منبع و طبقه مقایسه می‌شوند. مقدار غایب نشان‌دهندهٔ مشاهده‌نشدن است. صفر یک مقدار ثبت‌شده است.

| مجموعه | یک سند | کلید |
|---|---|---|
| university_graduates | پروندهٔ یک فارغ‌التحصیل | graduate_id |
| university_courses | یک درس در مجموعهٔ آموزشی | course_id |
| course_graduate_records | ارتباط یک درس و یک فارغ‌التحصیل | course_id + graduate_id؛ در نسخهٔ مصنوعی record_id |
| labor_market | مشاهدهٔ شاخص بازار برای یک مهارت و حوزهٔ شغلی | market_record_id |
| skill_mapping | انتساب مهارت به درس | skill + course_id؛ در نسخهٔ مصنوعی mapping_id |
| job_postings | یک آگهی در یک برداشت از منبع | collection_batch + posting_id |
| curriculum_catalog | عضویت یک درس در برنامهٔ درسی و برداشت مشخص | collection_batch + program_id + course_id |
| course_skill_evidence | شاهد متنی انتساب مهارت به درس | program_id + course_id + skill_id |

## فرهنگ فیلدها

| فیلد | معنای تحلیلی |
|---|---|
| graduate_id | شناسه فارغ التحصیل |
| major | رشته |
| graduation_year | سال فراغت |
| study_level | مقطع |
| job_title | عنوان شغل |
| job_field | حوزه شغلی |
| employment_months | ماه های اشتغال |
| career_relevance | ارتباط شغل با رشته |
| additional_training | آموزش تکمیلی |
| additional_skills | مهارت های تکمیلی |
| country | کشور |
| institution | مؤسسه |
| program_id | شناسه برنامه |
| year_calendar | تقویم سال |
| employment_status | وضعیت اشتغال |
| follow_up_months | مدت پیگیری به ماه |
| course_id | شناسه درس |
| course_name | نام درس |
| course_category | رده درس |
| course_type | نوع درس در برنامه |
| credits | واحددرسی |
| skills | مهارت های ثبت شده |
| source_reference | ارجاع ساختاریافته به منبع |
| record_id | شناسه رکورد |
| related_skills | مهارت های مرتبط |
| course_relevance | ارتباط درس |
| course_usage | کاربرد درس |
| skill_transfer | انتقال مهارت |
| graduate_satisfaction | رضایت فارغ التحصیل |
| market_record_id | شناسه مشاهده بازار |
| skill | برچسب مهارت |
| demand_score | امتیاز تقاضا |
| frequency | فراوانی |
| experience_level | سطح تجربه |
| source_type | نوع منبع |
| course_coverage | امتیاز پوشش درس |
| market_demand | امتیاز تقاضای بازار |
| market_gap | تفاضل تقاضا و پوشش |
| mapping_id | شناسه انتساب |
| skill_id | شناسه استاندارد مهارت |
| source_phrase | عبارت شاهد |
| posting_id | شناسه آگهی |
| activation_month | ماه فعال سازی |
| raw_skill_labels | برچسب های خام |
| posting_title | عنوان آگهی |
| skill_count | شمار مهارت های آگهی |
| term | نیمسال |
| term_status | وضعیت اطلاع از نیمسال |
| source_url | نشانی منبع |

منشأ با source، زمان مشاهده با observed_at، برداشت با collection_batch و دقت زمان با time_granularity ثبت می‌شود. published_at و valid_from/valid_until در صورت وجود بیانگر انتشار و بازهٔ اعتبارند. generator و generation_version امکان بازتولید سناریو را می‌دهند. شاخص مشتق‌شده طبقهٔ داده‌های ورودی خود را حفظ می‌کند. فیلد source_reference می‌تواند فایل، شمارهٔ صفحهٔ PDF یا چاپی، کد درس، شناسهٔ برنامه یا رکورد و sha256 داشته باشد.

## روابط و ردیابی

```mermaid
erDiagram
  university_courses ||--o{ course_graduate_records : course_id
  university_graduates ||--o{ course_graduate_records : graduate_id
  university_courses ||--o{ skill_mapping : course_id
  curriculum_catalog ||--o{ course_skill_evidence : scoped_course
```

رابطهٔ آخر پس از انتخاب نسخهٔ برنامه و رفع ابهام برداشت تعریف می‌شود. اتصال مستقیم روی course_id بین دانشگاه‌ها معتبر نیست. labor_market و job_postings دو grain متفاوت دارند. مقایسه با درس مستلزم تطبیق واژگان مهارت، طبقه، دامنه و مخرج است. عبارت شاهد در سرفصل فقط اشاره به مهارت را ثبت می‌کند. پیوند فارغ‌التحصیل و درس رابطهٔ علّی یا ارزیابی مهارت را اثبات نمی‌کند.

شاخص‌های پوشش اجباری مسیر تحصیلی دیگر در ابزار عملیاتی عرضه نمی‌شوند. پوشش مستند سرفصل در محتوای ملی، تطبیق محتوای درس با بازار، و شاخص‌های شکاف مستند مسیرهای جداگانه و حفظ‌شده‌اند.

## مرجع عددی سناریوی مهارت

در مولد supplement نسخهٔ ۱، تقاضای مهارت برابر پنج برابر فراوانی آن تقسیم بر بیشترین فراوانی مهارت است. پوشش برابر پنج برابر تعداد انتساب آن مهارت تقسیم بر شمار درس‌های supplement است. شکاف برابر تقاضا منهای پوشش است؛ مولد مؤلفه‌ها و سپس شکاف را تا دو رقم اعشار گرد می‌کند. این مقادیر امتیاز سناریو هستند. در [نمونهٔ مستقل](../../tests/test_data_layer_reference_case.py) برای مهارت d یک انتساب در دو درس و صفر اشاره در آگهی‌ها وجود دارد؛ پوشش ۲٫۵، تقاضا صفر و شکاف منفی ۲٫۵ است.

برای اجرای هر دو مرجع از ریشهٔ مخزن:
```powershell
python -m pytest -q tests/test_data_layer_reference_case.py
```

## Course alignment indicators

Formal Alignment (`observed_alignment_percent`) is retired because the operational datasets lack the formal course-skill verification it requires. Documented Content Alignment (`documented_content_alignment`) remains available from documented syllabus evidence. GapPriority 2.6.0 (documented alignment shortfall) and 1.0.0 (assessed competency priority) are retired. The legacy major comparison measures (graduate count, average career relevance and average employment months), course effectiveness measures (course–job relationship count, job field diversity, classified and unclassified relationships), and first destination measures (response coverage, respondent employment share and cohort employment share) are also retired. Operational student follow-up and observed employment rates remain available.
