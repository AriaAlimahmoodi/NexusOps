# WP-1 — موجودی زندهٔ Elasticsearch و n8n

## وضعیت خلاصه

- **Elasticsearch:** cluster `my-elk-cluster` در وضعیت **green**؛ ۱ node؛ ۱۳۲ shard اصلی فعال؛ هیچ shard بدون تخصیص یا delayed unassigned ندارد.
- گمانه‌های ثبت‌شده در `elasticsearch-live-inventory.json`: 48 alias، 74 index و 2 data stream.
- نسخهٔ n8n نصب‌شده در package local: **2.45.6**.
- n8n در `http://127.0.0.1:5678/healthz` پاسخ `{"status":"ok"}` داد.
- Ollama در `http://127.0.0.1:11434` در دسترس بود و دو مدل گزارش شد: `bge-m3:latest` و `qwen3:4b`.
- هیچ credential یا payload سندی در inventory ذخیره نشد.

## پنج alias ترکیب قبلی

| Alias | Target فعلی | تعداد دقیق |
|---|---|---:|
| `university_graduates_synthetic` | `university_graduates_synthetic__v_188ca87a745f4ad7` | 1,256 |
| `university_courses_synthetic` | `university_courses_synthetic__v_2cb6a7f4936c4fe7` | 367 |
| `course_graduate_records_synthetic` | `course_graduate_records_synthetic__v_7a9545b988bf46be` | 8256 |
| `skill_mapping_synthetic` | `skill_mapping_synthetic__v_0d29cfb679a44027` | 633 |
| `job_postings_synthetic` | `job_postings_synthetic__v_25eb52b283af40a0` | 600 |

جمع aliasهای این پنج dataset برابر **11,112** سند است و با گزارش تاریخی تطابق دارد؛ جمع یک فایل alias با backing indexها double-count محسوب نمی‌شود.

## تفکیک مجموعهٔ فردی و مجموعهٔ aggregate

- `labor_market` یک index رسمی ثبت‌شدهٔ 60 سندی است و alias synthetic برابر ندارد. این مجموعه برای demand/skill aggregate از `labor_market` خوانده می‌شود.
- `job_postings_synthetic` مجموعهٔ فردی 600 سندی است؛ تعداد postings و مجموع آمار مهارت یک واحد اندازه‌گیری متفاوت دارد.
- alias `job_postings_real` فعلاً به target `job_postings_real__v_623dced5e7334040` اشاره می‌کند و 29,900 سند دارد.
- registry همچنین `curriculum_catalog_real` و `course_skill_evidence_real` را به‌عنوان assets architecture دارد؛ هر دو نقش مستقل از skill_mapping دارند.

## تنظیمات و assetهای سیستمی

- تمام indexهای مشاهده‌شده در cat inventory دارای replica برابر صفر بودند؛ این با توسعهٔ تک-node و policy فعلی سازگار است.
- assetهایی با نام نقطه‌دار از نوع system-managed در inventory وجود دارند و نباید با project-owned indexes ادغام شوند.
- دو data stream مشاهده شدند؛ جزئیات نام/target در machine-readable inventory و بدون محتوای سند ذخیره شده است.

## n8n

- workflow فعال: `NexusOps-Agentic-Workflow`
- workflow ID: `AXPFfETDMRCczlY`
- نسخهٔ publication ثبت‌شده در SQLite: `a4313518-ab5a-4a3b-a101-089e32dfc05c`.
- workflow فعال با commit repository فعلی از نظر محتوای workflow برابر نیست؛ بنابراین نادیده‌گرفته یا فرض‌گیری به‌عنوان deployment جدید نمی‌شود و step deploy در WP-7 باید انجام شود.

## منابع دستور و محدودیت‌ها

- فایل machine-readable: [elasticsearch-live-inventory.json](./elasticsearch-live-inventory.json)
- specification جداگانهٔ نام‌برده‌شده در checkout یافت نشد. Text پیست‌شدهٔ owner مبنای Definition of Done این run است.
- inventory توسط `_cluster/health`, `_cat/nodes`, `_cat/aliases`, `_cat/indices`, `_mapping`, `_settings`, `_data_stream` و `_count` جمع‌آوری شد.
