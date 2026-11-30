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
| WP-2 | BLOCKED | contracts و Persian dictionary | `tools/dataset_registry.py` و [wp1-live-inventory-fa.md](./wp1-live-inventory-fa.md) | Registry موجود است، اما سند جداگانهٔ `NexusOps_Data_ELK_Finalization.fa.md` در checkout یا فایل‌های supplied پیدا نشد؛ data dictionary کامل از روی spec فایل قابل اثبات نبود. |
| WP-3 | PARTIAL | پنج alias synthetic و sentinel | [wp3-live-quality-audit.json](./wp3-live-quality-audit.json) | همهٔ 11,112 سند در five aliases با classification synthetic شمارش شدند؛ `graduate_year=9999` روی alias graduates برابر 0 بود. Audit کامل real provenance اجرایی نبود. |
| WP-4 | BLOCKED | publication/rollback | پیاده‌سازی atomic publisher و تست‌های موجود، live publication انجام نشد | هیچ alias در این run تغییر نکرد؛ controlled failure و rollback live اثبات نشد. |
| WP-5 | BLOCKED | relationship/lineage | Registry و alias inventory | مسیرهای course/graduate/course-skill موجود است، اما ER diagram و trace live کامل ایجاد نشد. |
| WP-6 | PARTIAL | metrics و stability | [wp3-live-quality-audit.json](./wp3-live-quality-audit.json)، suite 770 test | تعریف gap در کد موجود است، اما مرجع مستقل live برای همهٔ metricها کامل اثبات نشد. |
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
