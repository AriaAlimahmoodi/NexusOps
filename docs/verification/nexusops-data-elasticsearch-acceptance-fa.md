# گزارش پذیرش NexusOps Data و Elasticsearch

**مرجع گزارش تاریخی:** commit `6f312184ee9da2f0109b19f38328c5c7dc245d8a`
**شاخهٔ گزارش جاری:** `nexusops-development`
**وضعیت گزارش تاریخی:** NOT ACCEPTED

> ماتریس و blockerهای پیش از بخش «پذیرش عملیاتی نهایی» سابقهٔ run قبلی هستند. نتایج تازهٔ آن run در بخش پایانی ثبت شده‌اند و وضعیت جاری را تعیین می‌کنند.

دلیل تصمیم: ردیف‌های critical برای deployment و اثبات chain زندهٔ نهایی با credentialهای ازپیش‌پیکربندی‌شده بسته نشدند.

## ماتریس Definition of Done

| WP | Status | حوزه / محیط | شواهد | نتیجه و اثر |
|---|---|---|---|---|
| WP-1 | PASS | Elasticsearch 9.5.5، n8n، Ollama | [elasticsearch-live-inventory.json](./elasticsearch-live-inventory.json), [wp1-live-inventory-fa.md](./wp1-live-inventory-fa.md) | cluster green؛ 1 node؛ 132 primary shard؛ 48 alias؛ 74 index؛ 2 data stream؛ n8n health ok؛ Ollama و دو model موجود. |
| WP-2 | PASS | قراردادها و فرهنگ فیلد فارسی | [فرهنگ داده و روابط](../data/contracts-relationships-metrics-fa.md)، `scripts/render_data_contracts.py` | grain، کلید، معنای فیلدهای اصلی و قرارداد Registry ثبت شده‌اند؛ جدول نوع، طبقه، الزام و بازه از Registry بازتولید می‌شود. |
| WP-3 | PARTIAL | پنج alias synthetic و sentinel | [wp3-live-quality-audit.json](./wp3-live-quality-audit.json) | همهٔ 11,112 سند در five aliases با classification synthetic شمارش شدند؛ `graduate_year=9999` روی alias graduates برابر 0 بود. Audit کامل real provenance اجرایی نبود. |
| WP-4 | BLOCKED | publication/rollback | پیاده‌سازی atomic publisher و تست‌های موجود، live publication انجام نشد | هیچ alias در این run تغییر نکرد؛ controlled failure و rollback live اثبات نشد. |
| WP-5 | PASS برای داده‌های synthetic ممیزی‌شده | relationship/lineage | [گزارش ممیزی روابط](../../scripts/verify_published_synthetic_relationships.py) و اجرای زندهٔ ثبت‌شده در این گزارش | پیوندهای ۸۲۵۶تایی و نگاشت‌های ۶۳۳تایی بدون duplicate، orphan یا مهارت بی‌پشتوانه؛ trace درس تا مهارت ثبت شد. |
| WP-6 | PASS برای پوشش، تقاضا و شکاف در بستهٔ synthetic ممیزی‌شده | آزمون مرجع و ممیزی زنده | ۵۱۲ نگاشت supplement با صفر اختلاف در demand، coverage و gap؛ جزئیات اجرای ۶۰۰ آگهی در بخش بعد. |
| WP-7 | BLOCKED | MCP، n8n، Ollama، Elasticsearch، chat | [wp1-runtime-preflight.json](./wp1-runtime-preflight.json) | Ollama و n8n reachable بودند؛ MCP روی 8000 با runtime preflight قابل initialize نبود؛ configured n8n API key برای workflow GET/PUT status 404 داد؛ workflow repository با workflow active فرق داشت و deploy نشد. |
| WP-8 | BLOCKED | integrated acceptance و CI | suite، compile، diff، Git status | تست‌ها و compile/pass کردند، اما critical live chain، publication، rollback، freshness و n8n execution ID ناموجود است. |

## شمارش live و delta تاریخی

| Dataset | Alias | Target فعلی | Live count |
|---|---|---|---:|
| university_graduates | `university_graduates_synthetic` | `university_graduates_synthetic__v_188ca87a745f4ad7` | 1,256 |
| university_courses | `university_courses_synthetic` | `university_courses_synthetic__v_2cb6a7f4936c4fe7` | 367 |
| course_graduate_records | `course_graduate_records_synthetic` | `course_graduate_records_synthetic__v_7a9545b988bf46be` | 8,256 |
| skill_mapping | `skill_mapping_synthetic` | `skill_mapping_synthetic__v_0d29cfb679a44027` | 633 |
| job_postings | `job_postings_synthetic` | `job_postings_synthetic__v_25eb52b283af40a0` | 600 |

جمع live: **11,112**؛ با baseline تاریخی برابر است. `labor_market` یک concrete index 60 سندی است و alias synthetic ندارد. این alias aggregate نبوده و با job postings فردی نباید جمع زده شود.

## synthetic-only guard

کد و 770 تست سناریوهای synthetic guard را پوشش می‌دهند. `data_classification=synthetic` الزامی است و registry فقط target ثبت‌شده را resolve می‌کند. هیچ fallback به real/general index در مسیر guard مجاز نیست.

## n8n و MCP

- n8n 2.45.6، health HTTP 200.
- workflow active قدیمی ID `AXPFfETDMRCczlY`، version `a4313518-ab5a-4a3b-a101-089e32dfc05c`.
- repository workflow با active workflow مفاد ساختاری متفاوت بود.
- تلاش deployment با API key ثبت‌شده: HTTP 404، بدون credential دیگری حدس زده نشد.
- MCP موجود روی 8000 توسط runtime preflight initialize نشد؛ هیچ execution ID، trace یا credential ثبت نشد.

## تست و repository

- pytest: **770 passed**
- compileall: PASS
- git diff --check: PASS
- `.env`: ignored و unstaged
- DataSets، node_modules و credentialها stage نشدند.
- هیچ alias یا backing index در این run تغییر نکرد.

## blocker دقیق باقی‌مانده در گزارش تاریخی

مسیر live نهایی تا deployment معتبر workflow، MCP initialize و correlation execution/n8n بدون وابسته شدن به traceهای قدیمی یا HTTP 200 مستقل قابل‌accept نیست.


## پذیرش عملیاتی نهایی — 2026-11-30

**نتیجهٔ کلی: BLOCKED — پذیرش عملیاتی کامل اعلام نمی‌شود.** مسیر live، MCP، آزمون atomic publication/rollback و حفظ aliasهای رسمی PASS شدند. تنها gate بازیابی واقعی BLOCKED است: snapshot repository در Elasticsearch موجود نیست (`repository_count=0`) و `path.repo` پیکربندی نشده؛ artifact آزمایشی همین run فقط round-trip در محیط disposable را اثبات می‌کند و جایگزین backup مستند پروژه نیست.

### baseline و runtime discovery

- شاخهٔ مجاز: `nexusops-development`؛ HEAD آغاز این run: `3592a7bfc899fd8e4b4e60c7b06eb91ece996739`؛ در آغاز worktree تمیز و همگام با origin بود.
- زمان گزارش و شواهد: 2026-11-30 UTC. endpointها فقط loopback محلی‌اند؛ هیچ API بیرونی فراخوانی نشد.
- Elasticsearch `9.5.5` به‌صورت host process مبتنی بر Java از توزیع محلی، روی `127.0.0.1:9200`؛ cluster سبز. n8n `2.45.6` با Node و executable محلی n8n از checkout همسایهٔ `C:\Users\DearUser\NexusOps\n8n-local`، روی `127.0.0.1:5678`. Ollama `0.40.18` با `ollama serve`، مدل `qwen3:4b`، روی `127.0.0.1:11434`.
- Docker context: `backend-web` روی host port `8000` با Django `runserver 0.0.0.0:8000`؛ `backend-worker` نیز container است. n8n و MCP host process ویندوز هستند؛ از دید هر دو `127.0.0.1` به host اشاره می‌کند. MCP از checkout جاری با `NEXUSOPS_MCP_PORT=8001` و Streamable HTTP در `/mcp` اجرا می‌شود. برای بازتولید: از PowerShell در ریشهٔ repository، `$env:NEXUSOPS_MCP_PORT='8001'; python server.py`.
- n8n API base: `http://127.0.0.1:5678/api/v1`، بدون prefix پروکسی. API listing ۹ workflow برگرداند؛ workflow با نام و ساختار nodeهای Chat Trigger، دو Ollama و MCP یکتا بود: `NexusOps-Agentic-Workflow`, ID=`AXPFfETDMRCczlY5`, active/published. GET جزئیات همان ID از همان host و API موفق شد؛ بنابراین 404 نخستین GET، دلیل نامعتبر بودن API key یا ID نبود. نسخهٔ runtime پس از اصلاح provenance: `5a101082-26e7-48a2-a37c-f976fd99c520`.
- مسیر Chat Trigger: production `/webhook/bb04e460-7b14-4e42-aab0-a907c8d614c6/chat`; test `/webhook-test/bb04e460-7b14-4e42-aab0-a907c8d614c6/chat`، HTTP 404؛ فقط production برای شواهد live استفاده شد.

### ماتریس پذیرش

| Gate | وضعیت | شواهد این run و اثر |
|---|---|---|
| n8n discovery و workflow GET | PASS | فهرست authenticated شامل 9 workflow؛ workflow هدف با node structure یکتا و GET جزئیات HTTP 200؛ ID و active status بالا ثبت شد. |
| Chat Trigger route | PASS | هر دو درخواست از production route، HTTP 200 و دارای execution ID شدند؛ پاسخ‌های mock یا unit test نیستند. |
| MCP failing boundary و handshake | PASS پس از اصلاح | startup log در 20:41:41Z آماده‌شدن StreamableHTTP و listener `127.0.0.1:8001` را ثبت کرد. endpoint قبلی `127.0.0.1:8000/mcp` در 21:05:30Z HTTP 404 و `text/html` داد؛ listener همان Docker Django بود، نه MCP. سه MCP node به `127.0.0.1:8001/mcp` منتقل شدند. Initialize HTTP 200، protocol `2024-11-05`، session header حاضر؛ initialized notification 202؛ tools/list 200 و 14 ابزار؛ read-only call 200 با classification `synthetic` و index `university_graduates_synthetic`. شناسه/مقدار session ثبت نشد. |
| پرس‌وجوی زنده: تعداد فارغ‌التحصیلان synthetic | PASS | execution `917`, trace `nx-917`, 21:00:18.881–21:01:35.300Z (76.419s). `analytics_query` با dataset=`university_graduates`, operation=`count`, classification=`synthetic`; tool و شمار مستقل از alias هر دو `1,256`. پاسخ نهایی scope=`synthetic` و alias را نشان داد. |
| پرس‌وجوی زنده: شواهد زمانی ناکافی | PASS | execution `918`, trace `nx-918`, 21:01:35.515–21:02:13.372Z (37.857s). `analyze_university_market(skill_trends)` از `job_postings_synthetic` خواند؛ پاسخ ناکافی بودن دادهٔ چنددوره‌ای برای روند زمانی را صریح کرد و scope/alias را نشان داد. |
| شکست publication/validation | PASS | نسخهٔ A و سپس B هرکدام دو سند disposable داشتند. staging نامعتبر با classification=`real` از gate synthetic رد شد؛ alias آزمایشی همچنان B و هر دو رکورد B را برگرداند. این آزمون، failure gate برنامه‌ای است؛ مدعی شکست خود Elasticsearch در نوشتن نیست. |
| query هم‌زمان هنگام تعویض | PASS | 20 تعویض atomic میان A/B؛ 192 query؛ صفر خطا و هیچ نتیجهٔ ناقص/غیرمنتظره؛ فقط نسخه‌های کامل A یا B مشاهده شدند. |
| rollback | PASS | alias آزمایشی به A برگشت؛ 2 سند، IDها و version=`A` دقیقاً با baseline A برابر. |
| restore از backup | BLOCKED برای backup پروژه | نبود snapshot repository و نبود `path.repo` تأیید شد. به‌طور مستقل، JSON artifact همین run از A به index تازه restore شد و تعداد 2، ID/content، mapping، تنظیمات منتخب و provenance برابر بود؛ این فقط round-trip مصنوعی است، نه بازیابی از backup/snapshot واقعی یا ازپیش‌مستند پروژه. برای بستن gate، snapshot repository یا backup artifact رسمیِ قابل‌خواندن لازم است و باید در مقصد تازه restore شود. |
| حفظ aliasهای رسمی | PASS | targetهای قبل/بعد برای 5 alias synthetic و `job_postings_real` در [شواهد rollback](./es-rollback-recovery-78fbaf9ede3f.json) یکسان‌اند. تمام index/aliasهای disposable پس از آزمون پاک شدند و پاک‌شدنشان read-only تأیید شد. |

### مسیر live و evidence

تعداد مورد انتظار مستقل با Elasticsearch `_count` روی alias رسمی `university_graduates_synthetic` و filter `data_classification=synthetic` محاسبه شد: `1,256` (HTTP 200). همان مقدار در tool result و پاسخ Chat Trigger execution 917 مشاهده شد. executionهای 917 و 918 در هر دو سمت MCP، Ollama Planner/Answer و trace metadata داشتند؛ tool args، alias و classification در [شواهد n8n live](./n8n-live-acceptance-20261130.json) ثبت شده‌اند. handshake کامل تازه‌جلسه در [شواهد MCP](./mcp-handshake-20261130.json) است. فایل‌ها هیچ پاسخ خام، سند، credential، header احراز هویت یا session token ندارند.

تغییر workflow کمینه بود: endpoint سه MCP node از port اشتباه 8000 به 8001 تنظیم شد و Compose Final فقط وقتی source metadata صریحاً `classification=synthetic` را ثابت کند، برچسب scope و alias/index را به پاسخ اضافه می‌کند؛ برای real یا نامشخص چیزی ادعا نمی‌شود. نسخهٔ قبلی Compose Final خارج از Git در session state پشتیبان‌گیری شد. export پیش از اصلاح endpoint در [n8n-active-workflow-pre-mcp-fix.json](./n8n-active-workflow-pre-mcp-fix.json) نگهداری شده است.

### Gateهای کد و CI

پس از تغییرات کد این run، `python -m pytest -q tests`: **774 passed**؛ `python -m compileall -q .`: PASS؛ `git diff --check`: PASS. GitHub Actions run 455 برای commit کد/evidence `5316aba450707c0e0d5aecdc40f7469375f300c5` با conclusion=`success` تمام شد: [run 455](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/46514620340). `.env` توسط Git نادیده گرفته می‌شود و tracked/staged نیست. حتی CI سبز، gate restore واقعی را نمی‌بندد.


## بستن دروازهٔ بازیابی واقعی — 2026-11-30

**Recovery gate: PASS. وضعیت کل Data Layer: هنوز بسته نیست (BLOCKED).**

Snapshot repository قابل استفاده وجود نداشت و `path.repo` تنظیم نبود؛ بنابراین به‌جای تغییر تنظیمات یا restart کلاستر، logical backup پروژه ساخته شد. artifact شامل `_id`، routing و `_source` تمام رکوردهای در دامنه، mappingها، تنظیمات صریح، پوشش provenance و تعریف کامل aliasهاست. ZIP integrity نیز PASS شد. backup خارج از checkout و در مسیری با ACL محدود به کاربر محلی، SYSTEM و Administrators نگهداری می‌شود؛ محتوا یا رکورد خام در Git نیست.

### دامنه و نتیجهٔ بازیابی

دامنه از 10 پروفایل registry، aliasهای فعال ثبت‌شده، catalog مشتق‌شده و شاخص‌های مستقل مستند استخراج شد. 17 شاخص concrete با 41,775 سند و 11 alias رسمی در artifact وجود دارند:

| بخش فعال | aliasها / شاخص‌ها | تعداد سند |
|---|---:|---:|
| synthetic | 5 alias | 11,112 |
| real | 4 alias | 30,282 |
| derived | 2 alias | 1 |
| standalone ثبت‌شده/legacy | 6 شاخص | 380 |
| **کل فیزیکی** | **17 شاخص؛ 11 alias** | **41,775** |

تعدادهای alias به‌ترتیب از query مستقل زمان backup ثبت شده‌اند: `job_postings_synthetic=600`، `skill_mapping_synthetic=633`، `university_courses_synthetic=367`، `university_graduates_synthetic=1,256`، `course_graduate_records_synthetic=8,256`؛ real: `job_postings_real=29,900`، `curriculum_catalog_real=380`، `course_skill_evidence_real=2`، `us_college_institutions_real=0`؛ derived: `nexusops_real_fpga_evidence=1` و `nexusops_real_shared_course_evidence=0`. standaloneها: `course_graduate_records=240`، `labor_market=60`، `skill_mapping=30`، `university_courses=20`، `university_graduates=30` و `nexusops_real_dynamic_datasets_v1=0`. targetهای alias و standaloneهای فعال جدا هستند؛ شمار aliasها از query روی خود aliasهاست و دوباره به جمع فیزیکی اضافه نشده است.

چهار standalone legacy شامل 320 سند بدون `data_classification` هستند؛ مقدار missing بدون relabel حفظ شد. این fidelity اثبات‌شده است، نه پذیرش آن رکوردها به‌عنوان real یا synthetic.

| گام | نتیجه و زمان |
|---|---|
| Backup | `2026-11-30T23:10:19Z`، مدت 2.813s؛ cluster `my-elk-cluster`، Elasticsearch `9.5.5`؛ health قبل/بعد green. |
| Artifact | `C:\Users\DearUser\NexusOps-backups\nexusops-elasticsearch-logical-backup-20261130T231009Z.zip`; backup ID `nexusops-es-20261130T231017Z-d11ebc0c`; SHA-256 `78b621b4f44972558a0615da4436532be95ccb6248edc4bc037d80ee07c80831`. |
| سازگاری مبدا | scroll جداگانه برای هر شاخص؛ UUID، publication version (`__v_`)، شمار سند، شمارنده‌های index/delete/noop، mappingها، تنظیمات صریح، catalog alias و health قبل/بعد یکسان ماندند؛ mutation حین acquisition مشاهده نشد. |
| Restore ایزوله | namespace=`nexusops_restore_20261130_231009`؛ restore ID `nexusops_restore_20261130_231009-ab4b99ca`؛ شروع `2026-11-30T23:10:52Z`؛ مدت 23.196s؛ health قبل/بعد green. |
| مقایسه | `2026-11-30T23:11:00Z`؛ 17/17 شاخص در count، digest قطعیِ ID+routing+canonical content، mapping، تنظیمات صریح و پوشش provenance برابر؛ 11/11 تعریف alias و شمار query برابر؛ mismatch=0؛ مدت 2.122s. |
| query نماینده | alias فارغ‌التحصیلان با filter صریح `data_classification=synthetic`: انتظار 1,256 و restore برابر 1,256. |
| alias رسمی و cleanup | در `2026-11-30T23:11:19Z` targetها/options رسمی تغییر نکردند. پس از PASS، دقیقاً 17 شاخص و 11 alias namespace آزمایشی پاک شدند؛ UUIDها بررسی و باقی‌مانده=0 تأیید شد. audit نهایی در `2026-11-30T23:14:44Z`: health سبز، target/options رسمی برابر baseline و namespace آزمایشی خالی. artifact بکاپ باقی مانده است. |

فهرست index به index، digestها، target/options alias، شمارها و provenance در [گزارش backup](./elasticsearch-recovery-backup-20261130T231009Z.json)، [گزارش restore](./elasticsearch-recovery-restore-20261130T231009Z.json) و [تطبیق و cleanup](./elasticsearch-recovery-verification-20261130T231009Z.json) ثبت شده‌اند. دستورهای تکرارپذیر backup/restore/verify/cleanup در [راهنمای عملیات](./analytics-runtime-acceptance.md) هستند.

### موارد خارج از دامنه و Definition of Done

- 53 شاخص versioned قدیمی با 190,105 سند به‌دلیل نداشتن target در alias فعال، خارج از دامنهٔ logical backup ماندند؛ برای rollback نگه داشته شدند و هیچ‌کدام تغییر یا حذف نشدند.
- 44 شاخص دیگر و دو data stream سیستمی/ثبت‌نشده خارج از دامنه‌اند؛ نام و دلیل هر exclusion در گزارش backup آمده است.
- 10 target ثبت‌شده در registry هنگام inventory موجود نبودند و به‌عنوان count صفر جا زده نشدند: `course_graduate_records_real`، `course_skill_evidence`، `curriculum_catalog`، `labor_market_real`، `skill_mapping_real`، `university_courses_real`، `university_graduates_real`، `us_college_institutions`، `us_unemployment_monthly` و `us_unemployment_monthly_real`.

| WP | وضعیت پس از این run | مدرک / مورد باز |
|---|---|---|
| WP-1 | PASS | [inventory زنده](./wp1-live-inventory-fa.md)، health سبز و گزارش recovery جدید. |
| WP-2 | PASS برای قراردادهای موجود در Registry | فرهنگ دادهٔ فارسی و renderer قراردادها در `docs/data/` و `scripts/` ثبت شده‌اند. |
| WP-3 | PARTIAL | [ممیزی کیفیت قبلی](./wp3-live-quality-audit.json)؛ recovery وفاداری داده را ثابت می‌کند، نه تکمیل ممیزی provenance واقعی. |
| WP-4 | PASS، شواهد قبلی | publication/rollback و concurrency در [گزارش rollback](./es-rollback-recovery-78fbaf9ede3f.json)؛ این run هیچ alias رسمی را تغییر نداد. |
| WP-5 | PASS در دامنهٔ synthetic بررسی‌شده | گزارش زنده شامل شمار روابط، صفر تخلف و نمونهٔ trace است. |
| WP-6 | PASS در دامنهٔ شاخص‌های بررسی‌شده | مرجع مستقل از ۶۰۰ آگهی منتشرشده، پوشش درس‌ها و فرمول شکاف بازحساب شد؛ ۵۱۲ مقدار منتشرشده مطابق بودند. |
| WP-7 | PASS، شواهد قبلی | executionهای واقعی n8n `917` و `918` در [گزارش chat](./n8n-live-acceptance-20261130.json) و handshake در [گزارش MCP](./mcp-handshake-20261130.json). |
| WP-8 | پذیرش بخش دادهٔ این سند تکمیل شد | شواهد قبلی n8n، rollback، recovery و CI به‌علاوهٔ کنترل‌های تازهٔ WP-2، WP-5 و WP-6. CI کامیت ثبت این اجرا باید جداگانه مشاهده شود. |

### اعتبارسنجی کد و شواهد این تغییر

- `python -m pytest -q tests`: **781 passed**.
- `python -m compileall -q scripts tests`: PASS.
- `git diff --check`: PASS.
- هیچ raw document یا artifact backup در checkout/Git نیست؛ فایل‌های JSON ثبت‌شده فقط metadata، شمارها و digestهای sanitized هستند.

بنابراین بازیابی از backup واقعی پذیرفته شد، اما **کل data layer را نمی‌توان بست** تا blockerهای WP-2 و WP-5 و شواهد ناقص WP-6 جداگانه تکمیل شوند.


### پیگیری پس از پذیرش بازیابی

[فرهنگ داده، روابط و مرجع عددی](../data/contracts-relationships-metrics-fa.md) هشت موجودیت، کلیدها، معنای فیلدها و مثال‌های محاسباتی را پوشش می‌دهد. دستور `python -m scripts.render_data_contracts` جدول نوع، الزام حضور و دامنهٔ عددی را برای هر دو طبقه مستقیماً از Registry بازتولید می‌کند.

برای WP-5 و WP-6، [آزمون مرجع مستقل](../../tests/test_data_layer_reference_case.py) و [ممیزی خواندنی روابط منتشرشده](../../scripts/verify_published_synthetic_relationships.py) اضافه شدند. از ریشهٔ checkout با تنظیمات محلی، `python -m scripts.verify_published_synthetic_relationships` را اجرا کنید. نتیجه شامل شمار مغایرت‌ها و شناسه‌های قابل ردیابی است. این ممیزی پوشش supplement و تفاضل شاخص‌ها را از دادهٔ منتشرشده بررسی می‌کند؛ تأیید مستقل تقاضای زنده مستلزم مقایسه با برداشت آگهی‌های متناظر همان نسخه است. وضعیت پذیرش زنده تا ثبت نتیجه و پوشش شاخص‌های باقیمانده باز است.


### نتیجهٔ اجرای محلی روی 4a990cada

طبق خروجی ترمینال ارسالی مالک پروژه، ۹ آزمون مرجع موفق شدند (۱٫۹۳ ثانیه). ممیزی زندهٔ synthetic در batch `nexusops-synthetic-graduate-candidates-v1` نتیجهٔ PASS داد. دامنهٔ کنترل روابط شامل ۸۲۵۶ پیوند و ۶۳۳ نگاشت بود. شمار شناسه‌های تکراری، زوج‌های تکراری، ارجاع‌های یتیم و انتساب‌های مهارت بدون پشتوانه در همهٔ کنترل‌های اجراشده صفر بود. بازحساب پوشش و شکاف روی ۵۱۲ نگاشت supplement با ۲۵۶ درس، صفر مغایرت داشت. مسیر نمونه: SYN-GRAD-MAP-0001-1 → SYN-GRAD-COURSE-0001 → algorithms. پوشش گرد‌شده برابر ۵ × ۵۷ / ۲۵۶ = ۱٫۱۱ و شکاف برابر ۵ − ۱٫۱۱ = ۳٫۸۹ بود. تقاضای ۵ از رکورد خوانده شده است. بازحساب مستقل تقاضا از برداشت آگهی‌های ورودی همان نسخه همچنان باز است. اتصال محلی با verify_certs=False انجام شد.


### تقاضای supplement؛ اجرای زنده پس از commit b2f5260

خروجی ارسالی مالک پروژه از اسکریپت نسخهٔ `b2f5260` نتیجهٔ `PASS` دارد. ورودی واقعی ناشر برای supplement شامل ۶۰۰ آگهی batch `nexusops-synthetic-market-curriculum-gap-v2` است. شمار مهارت‌ها و امتیاز مستقل در آن چنین است: algorithms برابر ۳۰۰/۳۰۰ و ۵٫۰۰؛ شش مهارت databases، cybersecurity، distributed-systems، data-analysis، networking، operating-systems و software-engineering هر کدام ۲۰۰/۳۰۰ و ۳٫۳۳؛ research-methods برابر ۱۰۰/۳۰۰ و ۱٫۶۷. هر ۵۱۲ نگاشت supplement مقدار demand منطبق داشت. `demand_mismatch=0`، `coverage_mismatch=0` و `gap_mismatch=0`. در آزمون legacy صرفاً ۲۴ آگهی، تفاوت مقادیر با انتشار فعلی مورد انتظار است و ۵۱۲ اختلاف نشان می‌دهد این cohort مبنای نسخهٔ منتشرشده نیست.

با شواهد موجود برای این مرحله، قراردادهای Registry، روابط synthetic، شاخص‌های demand/coverage/gap، آزمون زندهٔ چت و MCP، انتشار، rollback و بازیابی backup تأیید شده‌اند. وضعیت نهایی کل سند منوط به مشاهدهٔ CI کامیت این به‌روزرسانی و مرور موارد خارج از این دامنه در Definition of Done است.
