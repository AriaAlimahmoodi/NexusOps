# گزارش پذیرش NexusOps Data و Elasticsearch

**مرجع:** commit `6f312184ee9da2f0109b19f38328c5c7dc245d8a`
**شاخه:** `nexusops-development`
**تصمیم نهایی:** NOT ACCEPTED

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

## blocker دقیق باقی‌مانده

مسیر live نهایی تا deployment معتبر workflow، MCP initialize و correlation execution/n8n بدون وابسته شدن به traceهای قدیمی یا HTTP 200 مستقل قابل‌accept نیست.
