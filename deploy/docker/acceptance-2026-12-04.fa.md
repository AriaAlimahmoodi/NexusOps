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

## هم‌زمانی در Session واحد n8n

پس از restart سرویس‌ها، دو درخواست به‌صورت موازی از یک Session تازهٔ n8n ارسال شدند؛ یکی برای شمارش فارغ‌التحصیلان آزمایشی و دیگری برای رفع ابهام شناسهٔ کوتاه درس `C002`. اجرای n8n و بررسی SQLite فقط‌خواندنی، session، traceها، workflow revision و زمان هم‌پوشانی را تأیید کردند.

- Verdict: `PASS`
- هر دو درخواست موفق بودند، session ID یکسان و trace IDها متمایز بودند.
- شمارش ۱۲۵۶ و فهرست دقیق شناسه‌های کامل درس‌ها تأیید شد؛ markerهای پاسخ‌ها با یکدیگر تداخل نداشتند.
- Workflow ID: `tful5Cg4acuqsUTJ`
- Workflow revision: `16094e51-567f-47ea-9d71-987fd541ae68`؛ هر دو اجرا روی همین revision موفق بودند.
- زمان هم‌پوشانی واقعی executionها در سمت n8n: ۹۱٬۸۷۸ میلی‌ثانیه.
- Traceها: `nx-11` و `nx-12`.
- گزارش اجرای کانتینری: `/evidence/same-session-concurrency.json`.

این نتیجه آزمون هم‌زمانی n8n در Compose فعلی را می‌بندد؛ خودکاربودن راه‌اندازی سرویس‌ها پس از reboot میزبان در این آزمون سنجیده نشده است.

## Observability و ثبت خطا

- برای traceهای موفق هم‌زمانی `nx-11` و `nx-12` لاگ‌های MCP با شناسهٔ درست ثبت شدند. `nx-11` رخدادهای شروع/پایان ابزار `search_elasticsearch` با مدت ۲٬۴۷۱٫۹۲۱ ms داشت. `nx-12` رخدادهای شروع/تکمیل Analytics با مدت ۳۵۶٫۱۱۴ ms داشت.
- آزمون فقط‌خواندنی فیلتر نامعتبر با request ID `obs-audit-d0e24bb1083f42a796f460e7d1a9588a` پاسخ کنترل‌شدهٔ `INVALID_FIELD` داد. MCP رخداد `Analytics request rejected` را در سطح `WARNING`، با همان request ID و مدت ۲۰۰٫۱۳۹ ms ثبت کرد؛ `CORRELATED_INVALID_FIELD_WARNING_FOUND=True`.
- علت: نتیجهٔ خطادار Analytics پیش از اصلاح به‌اشتباه با رخداد تکمیل موفق در سطح `INFO` ثبت می‌شد. اصلاح آن در commit `b3464aaccc17ef6e0e3384e3878aae59678f1db4` انجام شد و CI run `47362602146` موفق بود.
- سپس UI برای تولید/پذیرش `X-Request-ID`، درج آن در هدر پاسخ، ثبت access event ساختاریافته و اتصال `request_id` به `trace_id` n8n instrument شد. regression test در commit `0c1f2116ffe804c346fd2d82fce2ca8c61cfc9fd` اضافه شد و CI run `47364576904` موفق بود.
- آزمون Runtime روی image بازسازی‌شدهٔ Compose با درخواست «How many synthetic graduates are there?» موفق شد: HTTP 200، پاسخ ۱۲۵۶، یک نتیجهٔ موفق و صفر خطا. شناسهٔ ارسالی و هدر بازگشتی هر دو `obs-ui-recheck-392184b846164087898e32163da930e9` بودند؛ trace برابر `nx-15` بود.
- لاگ UI رخداد `UI chat completed` را با همان request ID و trace ثبت کرد و رخداد `UI request completed` را برای `POST /api/chat` با HTTP 200 و مدت ۴۶٬۰۵۱٫۹۱۹ ms نوشت.
- MCP رخدادهای `Analytics request accepted` و `Analytics request completed` را با request_id برابر `nx-15` برای `university_graduates/count` ثبت کرد؛ زمان اجرای ابزار ۱٬۲۲۸٫۵۴۷ ms بود. بنابراین correlation عملیاتی UI→trace عبوری از n8n→MCP با شناسه‌های runtime تأیید شد.
- در بازهٔ بررسی‌شده، کانتینر n8n خط لاگ هم‌بسته‌ای با این شناسه‌ها برنگرداند. اتصال n8n در این آزمون از trace برگشتی UI و رخدادهای MCP نتیجه‌گیری شد؛ جزئیات اجرای n8n برای همین trace به‌طور مستقل از SQLite/API استخراج نشده است. این محدودیت شواهد در پذیرش ثبت می‌شود.

## تفکیک Development از Local Production

پروفایل Dev روی همین PC با `-p nexusops-dev` و overlay فایل `compose.dev.yaml` از Production جدا اجرا شد.

- همهٔ سرویس‌های Dev در اجرای نخست healthy شدند؛ image برنامه `nexusops-dev-app` بود، UI روی loopback port 28018 و n8n روی 25678 منتشر شد.
- در بررسی metadata، برچسب همهٔ کانتینرهای Dev برابر project `nexusops-dev` بود.
- volumeهای Dev: `nexusops-dev_es-ca`, `nexusops-dev_es-data`, `nexusops-dev_es-node-tls`, `nexusops-dev_n8n-data`, `nexusops-dev_ui-state`.
- volumeهای Production با پیشوند `nexusops-local_` بودند؛ اشتراک volume برابر صفر بود.
- Elasticsearch محیط Dev پس از راه‌اندازی مجدد healthy شد و فهرست ایندکس‌های پروژه خالی بود؛ هیچ دادهٔ پروژه‌ای در Dev دیده نشد.
- شمارش `university_graduates_synthetic` در Local Production پس از آزمون همچنان ۱۲۵۶ بود و شناسهٔ کانتینرهای در حال اجرای Production تغییر نکرد.
- در هر دو اجرا، سرویس‌های Dev با `stop` متوقف شدند؛ volumeهای Dev حذف نشدند.

نتیجه: جداسازی پیکربندی، image، project، volume، پورت و دادهٔ آزمایشی Development از Local Production برای این پروفایل پذیرفته شد. راه‌اندازی خودکار پس از reboot ویندوز هنوز آزموده نشده است.

## راه‌اندازی خودکار و بازیابی پس از reboot ویندوز

آزمون اول پس از reboot نشان داد Docker Engine هنوز بالا نیامده است. Docker Desktop سپس دستی اجرا شد؛ چهار کانتینر Production با restart policy `unless-stopped` سالم شدند، داده‌ها دست‌نخورده ماندند و آزمون زندهٔ UI/MCP نیز موفق بود. گزینهٔ شروع Docker Desktop هنگام ورود به ویندوز فعال شد و آزمون reboot دوباره انجام گرفت، بدون بازکردن دستی Docker Desktop.

شواهد reboot دوم، گزارش `NexusOps-Phase3-after-second-reboot.json`:

- Docker Engine نسخهٔ `29.9.3` پس از ورود خودکار آماده بود.
- کانتینرهای `ui`, `mcp`, `n8n`, و `elasticsearch` همگی `healthy` شدند؛ پورت‌های UI و n8n فقط روی loopback ویندوز bind بودند.
- UI و n8n readiness هر دو HTTP 200 بودند.
- مدل‌های Ollama `bge-m3:latest` و `qwen3:4b` در دسترس بودند.
- شمارش هر هشت alias ثبت‌شده با baseline پیش از reboot تطبیق داشت: graduates=1256، courses=367، graduate links=8256، skill mapping=633، synthetic jobs=600، real JobVision jobs=29900، real curriculum=380 و real course evidence=2.
- آزمون زندهٔ چت HTTP 200 داد؛ trace `nx-17`، یک نتیجهٔ موفق، صفر خطا و پاسخ شمارش 1256 ثبت شد. request ID ارسالی و بازگشتی یکسان بود: `post-reboot-eef294800152404b9cf0f97d373a7387`.

نتیجه: راه‌اندازی خودکار Docker Desktop پس از ورود به ویندوز، restart policy کانتینرها، ماندگاری داده و مسیر زندهٔ UI تا Elasticsearch/Ollama در دامنهٔ همین PC محلی پذیرفته شد.
## وضعیت

پذیرش Docker Compose برای داده‌های فعالِ پروژه، مسیر پرسش‌وپاسخ واقعی و آزمایشی، ماندگاری پس از restart و reboot ویندوز، تفکیک Development/Local Production، هم‌زمانی دو درخواست در Session واحد و correlation مشاهده‌پذیری UI/MCP تکمیل شد. سرویس Ollama عمداً روی میزبان ویندوز و متصل به GPU باقی مانده است. این پذیرش به معنی انتشار عمومی یا انتقال داده‌های تاریخی و خارج از فهرست رسمی پروژه نیست.
