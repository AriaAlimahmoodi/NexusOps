# NexusOps — پذیرش Compose روی ویندوز، ۴ دسامبر ۲۰۲۶

کامیت کد Compose اجراشده: `9cd9b4351147f14bbf390fb90497f694ea222732`. n8n کانتینری نسخهٔ 2.45.6 و workflow `tful5Cg4acuqsUTJ` را اجرا کرد. Ollama و مدل `qwen3:4b` روی میزبان ویندوز باقی ماندند و دسترسی n8n با `OLLAMA_MODEL_READY` تأیید شد. این پذیرش به revision مستقل نمونهٔ n8n بومی ویندوز ارجاع نمی‌دهد.

## پذیرش Compose و دادهٔ آزمایشی

- `nx-1` مسیر Production Chat و کنترل دامنهٔ Purdue را تأیید کرد.
- `nx-3` پیش از restart، شمارش ۱۲۵۶ فارغ‌التحصیل آزمایشی را با یک نتیجهٔ موفق و صفر خطا برگرداند.
- پس از توقف و شروع مجدد Compose، هر چهار سرویس اصلی سالم شدند و دو مرحلهٔ راه‌اندازی با کد صفر پایان یافتند.
- `nx-4` پس از restart همان ۱۲۵۶ را برگرداند. UTF-8 پاسخ HTTP با خواندن مستقیم بایت‌ها تأیید شد. `COMPOSE_RESTART_ACCEPTANCE_PASSED` ثبت شد.

| alias | شمارش تأییدشده |
|---|---:|
| university_graduates_synthetic | 1256 |
| university_courses_synthetic | 367 |
| course_graduate_records_synthetic | 8256 |
| skill_mapping_synthetic | 633 |
| job_postings_synthetic | 600 |

SHA-256 آرشیو آزمایشی منتشرشده: `82f9db9fea80ceed4ab9b193b9733ae0acc999b638054119d3b738c49bbcc8f2`.

## انتقال و پذیرش دادهٔ فعال Elasticsearch

بکاپ منطقی از کلاستر مبدأ Elasticsearch 9.5.5 با سلامت سبز تهیه شد. شناسهٔ بکاپ `nexusops-es-20261204T110048Z-de281def` و SHA-256 آرشیو `0f1ab8cb220f9667a8f9bc9dd1a14cb2eef523b1d9ffa2f72b12d1fefb2abab1` است. سازگاری فهرست ایندکس‌ها و aliasها پیش و پس از برداشت تأیید شد و تغییری در منبع تشخیص داده نشد.

- بکاپ و بازیابی ایزوله شامل ۱۷ ایندکس فعال و ۴۱٬۷۷۶ سند بود.
- تمام شمارش‌ها، digest محتوای سندها، mappingها، تنظیمات و تعریف aliasها در بازیابی تطبیق داشتند؛ `mismatches=[]` و `overall=PASS`.
- بازیابی ابتدا با پیشوند `nexusops_migration_de281def` انجام شد. سپس شش alias واقعی به‌صورت افزایشی به هدف‌های بازیابی‌شده وصل شدند. پنج alias آزمایشی موجود تغییر نکردند.
- aliasهای واقعی پس از اتصال: `job_postings_real` (۲۹٬۹۰۰)، `curriculum_catalog_real` (۳۸۰)، `course_skill_evidence_real` (۲)، `nexusops_real_fpga_evidence` (۱)، `nexusops_real_shared_course_evidence` (۰)، و `us_college_institutions_real` (۰).
- ۵۳ ایندکس نسخهٔ تاریخی با ۱۹۰٬۱۰۵ سند، ۴۴ ایندکس خارج از فهرست رسمی پروژه، و دو data stream مدیریت‌شدهٔ Elasticsearch/Kibana در این انتقال وارد نشدند. دادهٔ مبدأ دست‌نخورده باقی ماند.

## آزمون مسیر زنده و پایداری پس از restart

پس از افزودن aliasها، مسیر UI کانتینری تا n8n، MCP و Elasticsearch برای داده‌های آزمایشی و واقعی پاسخ موفق داد. سپس سرویس‌های `elasticsearch`, `mcp`, `n8n`, و `ui` در Compose restart شدند و همان آزمون‌ها دوباره اجرا شدند:

| trace | سناریو | نتیجه |
|---|---|---|
| nx-8 | شمارش فارغ‌التحصیل آزمایشی: ۱۲۵۶ | موفق؛ ۱ نتیجه، ۰ خطا |
| nx-9 | تقاضای Python در JobVision، ژانویه و فوریهٔ ۲۰۲۳ | موفق؛ سهم‌ها ۶٫۱۷٪ و ۶٫۲۳٪ |
| nx-10 | همسویی محتوای دروس با بازار ایران | موفق؛ ۱ نتیجه، ۰ خطا |

`ALL_PASSED=True`. این آزمون، ماندگاری aliasها و داده‌های منتقل‌شده پس از restart را در محیط Compose تأیید می‌کند.

## وضعیت

پذیرش Docker Compose برای داده‌های فعالِ پروژه، مسیر پرسش‌وپاسخ واقعی و آزمایشی، و ماندگاری پس از restart تکمیل شد. سرویس Ollama عمداً روی میزبان ویندوز و متصل به GPU باقی مانده است. این پذیرش به معنی انتشار عمومی یا انتقال داده‌های تاریخی و خارج از فهرست رسمی پروژه نیست.
