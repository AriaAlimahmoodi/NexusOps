# NexusOps V1 — DI.7: ثبت قرارداد و دسترسی تحلیلی به دیتاست‌های جدید

**وضعیت:** DI.7-A روی commit `ddbc4bfd411eaa6d207fd22e6b6db4048d9d679d` و DI.7-B روی commit `ae3e9613a5329a994438ba48eba55ecc72ade53c` آزمون شدند. DI.7-C آمادهٔ آزمون محیط واقعی است. این گفتگو به Registry و دسترسی تحلیلی محدود است؛ دریافت فایل/داده و UI مربوط به آن مسیر کاری جداگانه‌ای دارد.

## مبنای بررسی

- شاخهٔ `nexusops-v1` روی commit `119ecf8d2069debb6a6c9f2a929ac6cb62c547c5` بررسی شد.
- `tools/dataset_registry.py` نمایهٔ اصلی را به‌شکل ثابت در `DATASET_PROFILES` و محدودهٔ عملیاتی را در `_DATASET_SEMANTICS` نگه می‌دارد.
- `tools/semantic_relationships.py` روابط مجاز را به‌شکل ثابت تعریف می‌کند؛ `RelationshipAccess` فقط همین نام‌های ثبت‌شده را می‌پذیرد.
- DI.3 کشف ساختار و پیشنهاد قرارداد ناشناخته را انجام می‌دهد، اما صریحاً ثبت، مجوز، انتشار یا دسترسی تحلیلی را اعطا نمی‌کند.
- مسیر قدیمی skill/course در `tools/persian_ui/datasets.py` رکوردها را داخل یک سند با شناسهٔ دیتاست در `nexusops_real_dynamic_datasets_v1` ذخیره می‌کند؛ این نمایش، فیلدهای هر ردیف را برای فیلتر و aggregation مستقل در `AnalyticalAccess` ارائه نمی‌کند.
- `AnalyticalAccess`، planner و محاسبات از قراردادهای ثابت برای نوع فیلد، نقش، classification، grain و alias استفاده می‌کنند. وجود ایندکس به‌تنهایی آن را قابل تحلیل نمی‌کند.

## دامنهٔ DI.7

قرارداد ناشناخته فقط پس از تأیید مالک ثبت و نسخهٔ فعال آن از Registry کشف شود. دسترسی تحلیلی فقط از مسیر `AnalyticalAccess` و قراردادهای تایپ‌شده انجام شود. رابطهٔ بین دیتاست‌ها فقط با تعریف و تأیید صریح رابطه مجاز است؛ از نام یا شباهت فیلدها رابطه استنتاج نشود.

این بخش مسئول بازطراحی MCP یا n8n نیست؛ اتصال آن‌ها در DI.8/DI.9 می‌ماند. محاسبات جدید دامنه‌ای نیز خارج از این بخش‌اند، مگر آنکه قرارداد موجود Phase 5 آن‌ها را پشتیبانی کند.

## طرح پیشنهادی برای نخستین برش

1. `tools/dataset_registry.py` مرجع واحد API باقی بماند؛ مصرف‌کنندگان دیگر Registry موازی نسازند.
2. قراردادهای جدید immutable و versioned باشند؛ نسخهٔ فعال با یک اشاره‌گر مشخص شود. نسخهٔ قبلی تا پذیرش مهاجرت/rollback باقی بماند.
3. برای دادهٔ record-grain، هر ردیف سند مستقل با mapping صریح و strict باشد؛ alias منطقی از ایندکس فیزیکی نسخه‌دار جدا بماند.
4. قرارداد فعال حداقل شامل dataset ID/version، grain، identity، classification، provenance، فیلدهای تایپ‌شده و نقش‌دار، عملیات مجاز، مقصد storage و سیاست سازگاری باشد.
5. اگر ثبت یا فعال‌سازی قرارداد ناقص ماند، داده از دسترسی تحلیلی پنهان بماند. هر درخواست به دیتاست/فیلد/عملیات ثبت‌نشده پیش از تماس با Elasticsearch رد شود.
6. مسیر دریافت فایل/داده در این گفتگو پیاده‌سازی نمی‌شود. DI.7 فقط alias و mapping آماده‌شده از مسیر جداگانه را پیش از فعال‌سازی بررسی می‌کند و سپس قرارداد فعال را برای دسترسی تحلیلی به کار می‌برد.
7. رابطه‌ها در آغاز خالی/غیرفعال بمانند و فقط با قرارداد مستقل و تأیید مالک فعال شوند.

## تصمیم‌های تأییدشده برای پیاده‌سازی

ممیزی DI.1 این موارد را به‌عنوان تصمیم‌های باز مالک ثبت کرده است:

1. **محل ماندگاری Registry پویا:** شاخص مرکزی و نسخه‌دار در Elasticsearch، یا مخزن تراکنشی محلی مانند SQLite. پیشنهاد این سند: Registry مرکزی Elasticsearch تا UI، MCP و ابزارهای تحلیل یک نسخهٔ فعال را ببینند؛ دسترسی‌ها همچنان از رابط typed عبور کنند.
2. **storage دادهٔ جدید:** پیشنهاد این سند: ایندکس record-level با mapping strict و alias منطقی اختصاصی، با نگهداشت نسخهٔ پیشین؛ نه قرار دادن آرایهٔ رکوردها در یک سند singleton.
3. **مرز با دریافت داده:** دریافت فایل/داده و UI آن خارج از این گفتگوست؛ این فاز با یک alias و mapping از پیش آماده‌شده کار می‌کند.
4. **سیاست رابطه:** پیشنهاد این سند: رابطه به‌صورت پیش‌فرض وجود ندارد؛ فقط رابطهٔ دارای کلید، grain، cardinality، رفتار duplicate/unmatched و تأیید مالک ثبت شود.

مالک طرح را تأیید کرد. بنابراین این انتخاب‌ها مبنای اجرای DI.7 هستند؛ فعال‌سازی آن‌ها مرحله‌به‌مرحله و پس از پذیرش هر commit انجام می‌شود.

## معیار پذیرش

- قرارداد تازه بدون ثبت و تأیید قابل کشف یا اجرا نباشد.
- نسخهٔ ثبت‌شده از Registry به alias و mapping درست حل شود.
- هدف، فیلد، classification یا عملیات غیرمجاز پیش از تماس backend رد شود.
- تغییر سازگارِ schema طبق سیاست نسخه پذیرفته شود؛ تغییر ناسازگار نسخهٔ فعال را بی‌صدا جابه‌جا نکند.
- دسترسی read-only و typed از `AnalyticalAccess` روی دیتاست تازه اجرا شود.
- تحلیل مشترک دیتاست قدیمی و جدید فقط بر پایهٔ قراردادهای سازگار و رابطهٔ صریح انجام شود؛ نتیجه با محاسبهٔ مستقل برابر باشد.
- قطع فرایند میان انتشار داده و فعال‌سازی Registry قابل بازیابی باشد و دادهٔ ثبت‌نشده در دسترس تحلیل قرار نگیرد.
- تست‌های عدم‌تماس backend برای درخواست‌های غیرمجاز، سازگاری نسخه، replay، و بازیابی شکست همگی موفق باشند.

## مراحل اجرایی پیشنهادی

| گام | خروجی |
|---|---|
| DI.7-A | مدل و اعتبارسنج قرارداد versioned، مستقل از LLM |
| DI.7-B | ماندگاری Registry، مالکیت/تأیید، و وضعیت فعال نسخه |
| DI.7-C | بررسی alias و mapping موجود پیش از فعال‌سازی قرارداد؛ بدون ایجاد index یا دریافت رکورد |
| DI.7-D | اتصال قرارداد پویا به scope، field resolver، planner و `AnalyticalAccess` |
| DI.7-E | رابطه‌های صریح، دسترسی ترکیبی کنترل‌شده، و regression با انتظار مستقل |

DI.7-A مدل نسخه‌دار و اعتبارسنج مستقل از LLM را فراهم می‌کند.

DI.7-B لایهٔ داخلی ماندگاری نسخه‌ها، تأیید مبتنی بر digest و اشاره‌گر فعال با compare-and-set را اضافه می‌کند؛ API عمومی از `tools.dataset_registry` می‌گذرد. سند Registry با mapping سخت‌گیرانه ذخیره می‌شود، محتوای قرارداد برای جست‌وجوی مستقیم index نمی‌شود و نسخهٔ ثبت‌شده تغییرناپذیر است. نتیجهٔ آزمون سیستم واقعی: ۴۳ مورد موفق.

در DI.7-C فعال‌سازی فقط زمانی انجام می‌شود که alias دقیقاً به index فیزیکی ثبت‌شده اشاره کند و mapping سخت‌گیرانه با قرارداد تأییدشده برابر باشد. این مرحله هیچ index یا رکوردی نمی‌سازد و به دریافت فایل/داده دست نمی‌زند.

## پذیرش محدود DI.7-C — ۲۰۲۶-۱۲-۱۶

این بررسی فقط قرارداد فعال دیتاست آزمایشی `nexusops_di7_test_real` نسخهٔ `1.0.0` را پوشش می‌دهد؛ هیچ تغییر کد، داده، index، alias یا mapping انجام نشد.

| کنترل | نتیجه و شاهد |
|---|---|
| Registry نسخه‌دار | وضعیت نسخه `approved` است؛ نسخهٔ فعال `1.0.0` و digest برابر `073ec85126727956816fbd9a18dab84209a884a24041c154d652d32dd77ea8ab` است. digest رکورد فعال با نسخهٔ تأییدشده برابر بود. |
| alias و backing index | `nexusops_di7_test_real` دقیقاً به `nexusops_di7_test_real__v_1_0_0` اشاره می‌کند؛ alias هدف دیگری ندارد. |
| mapping | mapping زنده با `dynamic: strict` و mapping قرارداد، شامل `record_id: keyword`، `collection_batch: keyword` و `data_classification: keyword` برابر است. فیلدهای قابل‌انتخاب قرارداد: `record_id`؛ `collection_batch` فیلد provenance است. |
| خواندن typed از MCP | `count` با scope عملیاتی از رابط MCP و بدون فیلتر صریح اجرا شد؛ قرارداد به‌طور خودکار `data_classification=real` را اعمال کرد. پاسخ `success`, `complete=true`, `requests=1`, `total_documents=1`, trace `66e7db18d9134ca4a3622f10c6e35d2b` بود. |
| تطبیق مستقل | شمارش مستقیم read-only روی همان alias با شرط `data_classification=real` برابر `1` شد؛ timeout رخ نداد و shard ناموفق `0` بود. |
| روابط | آرایهٔ روابط قرارداد خالی است و جست‌وجوی محدود Registry هیچ active relationship pointer نیافت. بنابراین هیچ رابطهٔ بین‌دیتاستی برای این دیتاست فعال نشده است. |
| رد رابطهٔ ثبت‌نشده | آزمون fixture با Registry خالی، درخواست رابطهٔ ثبت‌نشده را با `invalid_request` و `requests=0` رد کرد؛ هیچ analytical data read انجام نشد. بررسی metadata Registry برای تشخیص نبودن قرارداد انجام شد. |
| وضعیت سرویس | کانتینرهای UI و MCP روی image یکسان `nexusops-app:di7-replay-local` با image ID `sha256:bc53567e1843bc98e42ccfb9ba9676722eb5097d80cb78dea8b0119b1a75f7d7` و هر دو healthy بودند. هر سه گره Elasticsearch نیز `running/healthy` و بدون restart بودند. |

بررسی API سلامت کلاستر با هویت خواندنی MCP با `403` متوقف شد؛ این هویت مجوز `cluster:monitor/health` ندارد و برای این پذیرش مجوزی به آن اضافه نشد. این محدودیت با سلامت کانتینرها و count موفق بدون shard failure ثبت می‌شود؛ پاسخ مستقل از API سلامت کلاستر در این نشست در دسترس نبود. trace قبلی `17cb3fd05e604399a205c571c04d25fe` در لاگ‌های فعلی UI/MCP پیدا نشد، بنابراین برای تأیید provenance از شمارش قبلی استفاده نشد و اجرای تازهٔ بالا ثبت شد.

آزمون‌های متمرکز محلی: `pytest -q tests/test_dynamic_dataset_registry_store.py tests/test_dynamic_relationship_registry.py tests/test_semantic_execution.py::test_unsupported_relationship_or_unverified_skill_never_executes` — **۲۰ passed، ۰ failed، ۰ skipped**. یک هشدار pytest دربارهٔ مسیر cache موجود ثبت شد؛ آزمون‌ها موفق بودند.

**نتیجهٔ این برش:** alias/mapping، فعال‌بودن نسخه، typed read و تطبیق عددی DI.7-C برای دیتاست آزمایشی تأیید شدند. این نتیجه پذیرش عمومی همهٔ دیتاست‌های پویا یا رابطه‌های پویا نیست و مجوزی برای ایجاد رابطه صادر نمی‌کند.

## DI.7-E — پذیرش زندهٔ رابطه: مسدود — ۲۰۲۶-۱۲-۱۶

### نتیجهٔ نهایی DI.7-E — ۲۰۲۶-۱۲-۱۷

**PASS.** UI و MCP با image مشترک `nexusops-app:di7e-local` و شناسهٔ `sha256:602b795e6af048b28de88498c56fa2ce55e14cd9c35e336420a0e25e4ac0a148` سالم‌اند. image از runtime موجود و اصلاحات checkout روی پایهٔ `17dc116cd2930b02e3ba6afd753e69885fa9e3f2` ساخته شد. Compose از تنظیمات مؤثر کانتینرها بازیابی شد و nginx موجود برای بازیابی ارتباط با MCP بازخوانی شد.

دیتاست `nexusops_di7_course_assessment_demo` نسخهٔ `1.0.0` با digest `d93b0ed166ed96accb50ff23ff724fd158794d81cadf8ffeece4b7f775e602fb` منتشر و فعال شد. بازخوانی سه رکورد و تطبیق mapping سخت‌گیرانه و backing یکتا `nexusops_di7_course_assessment_demo__v_1_0_0` موفق بود. رابطهٔ `di7_national_course_assessment` نسخهٔ `1.0.0` با digest `2b42c17b92cbaa8402332416bf5030d3d4f465ef2617511226ba80914829e0a4` فعال شد.

اجرای HTTPS MCP با شناسهٔ `fe24d2e2f38d485a8f8917173cd002e3` کامل بود و سه خواندن مصرف کرد. فیلترها برنامهٔ `iran_national_computer_engineering_bsc` و دو درس CSE-101 و CSE-102 بودند. منشأ چپ real و منشأ راست synthetic بود. Elasticsearch مستقل برای هر درس یک عضویت و به ترتیب ۲ و ۱ ارزیابی گزارش کرد و هیچ shard ناموفق یا timeout نداشت. نتیجهٔ MCP برای هر دو کلید برابر بود. پذیرش بر پایهٔ کلید مرکب و تعداد تطابق انجام شد و شناسهٔ محافظت‌شدهٔ رکورد به خروجی افزوده نشد. هر پنج alias عملیاتی از نظر مقصد، mapping و شمارش با مبنا برابر بودند.

شاهد قبلی DI.7-C با trace `66e7db18d9134ca4a3622f10c6e35d2b` برقرار است و پذیرش زندهٔ Stage 3 تکمیل شد.

**Verdict: BLOCKED.** اجرای مثبت رابطهٔ پویا انجام نشد، چون Registry هیچ رابطهٔ پویا و فعالی ندارد و برای قرارداد آزمایشی نیز کلید رابطهٔ دارای معنای مشترک با دیتاست ثابت ثبت نشده است. trace یا نتیجهٔ join برای این بررسی وجود ندارد؛ شمارش DI.7-C بالا شاهد مثبت رابطه محسوب نمی‌شود.

### پیگیری بستهٔ Stage 3 — ۲۰۲۶-۱۲-۱۷

پس از تخصیص نقش‌ها، UI مجوز مدیریت، خواندن و نوشتن مقصد جدید را داشت و MCP به خواندن و metadata محدود بود. نسخهٔ `1.0.0` دیتاست جدید با digest `d93b0ed166ed96accb50ff23ff724fd158794d81cadf8ffeece4b7f775e602fb` از مسیر Registry ثبت و به وضعیت `approved` رسید. انتشار و فعال‌سازی هنوز انجام نشده‌اند. متادیتای Compose کانتینر UI مقدار `-` را برای منبع پیکربندی گزارش کرد و مسیر فایل قابل استفاده برای بازسازی همان پیکربندی را مشخص نکرد.

به‌روزرسانی بعدی: مسیر بازبینی و انتشار محلی طبقه‌بندی را از قرارداد مصوب می‌گیرد و اختلاف طبقه‌بندی را رد می‌کند. بستهٔ تطبیق‌داده‌شده در `artifacts/di7-stage3` قرار دارد. مقصد `nexusops_di7_course_assessment_demo` با backing `nexusops_di7_course_assessment_demo__v_1_0_0` و digest دیتاست `d93b0ed166ed96accb50ff23ff724fd158794d81cadf8ffeece4b7f775e602fb` است. digest رابطهٔ `di7_national_course_assessment` نسخهٔ `1.0.0` برابر `2b42c17b92cbaa8402332416bf5030d3d4f465ef2617511226ba80914829e0a4` است. آزمون‌های متمرکز محلی ۶۲ موفق داشتند.

مانع جاری دسترسی Elasticsearch است. بررسی زندهٔ مجوزها نشان داد UI برای alias و backing جدید مجوزهای بررسی‌شدهٔ ایجاد، مدیریت، نوشتن، خواندن و metadata را ندارد. MCP نیز مجوز خواندن و metadata روی این دو مقصد ندارد. ثبت، انتشار، فعال‌سازی، deploy و اجرای زنده در این بررسی انجام نشدند. شمارش مورد انتظار از بسته برای CSE-101 برابر ۲ و برای CSE-102 برابر ۱ است.

- **BLOCKED در بازبینی و انتشار دیتاست.** قرارداد `di7_course_assessment_demo` نسخهٔ `1.0.0` از نوع synthetic است و alias مستقل `di7_course_assessment_demo_synthetic` دارد. `approved_publication_contract()` فقط شناسه‌های دارای پیشوند `nexusops_di7_`، طبقه‌بندی real و alias برابر شناسه را می‌پذیرد. `review_versioned_records()` نیز طبقه‌بندی real را الزام می‌کند. قرارداد و دادهٔ ارسالی ثبت یا منتشر نشدند.
- پیش‌بررسی زنده با حساب خواندنی MCP برای برنامهٔ `iran_national_computer_engineering_bsc` و شرط‌های `record_type=course_membership` و `data_classification=real` دقیقاً یک رکورد برای هر یک از CSE-101 و CSE-102 یافت. پاسخ کامل بود و shard ناموفق یا timeout نداشت. CSV به‌ترتیب دو و یک ارزیابی synthetic دارد.
- قرارداد رابطهٔ `di7_national_course_assessment` نسخهٔ `1.0.0` کلید مرکب `(program_id, course_id)`، cardinality یک به چند، `enforce_cardinality` و `include_anchor` را مشخص می‌کند. نسخه و digest فعال برای هیچ‌یک از دو قرارداد جدید وجود ندارد. trace و نتیجهٔ مستقل join در محیط زنده ثبت نشد.
- تغییر محلی کنترلر، درخواست رابطهٔ نسخه‌دار را به `RelationshipAccess` می‌فرستد و نسخه و دیتاست مبدأ را پیش از خواندن داده بررسی می‌کند. فیلدهای محافظت‌شده در projection ضمنی رابطه مسدودند. `record_id` نیز در فهرست محافظت‌شده است؛ تطبیق شناسهٔ هر ارزیابی در خروجی MCP به شناسهٔ عمومیِ مجاز نیاز دارد.
- HEAD برابر `17dc116cd2930b02e3ba6afd753e69885fa9e3f2` بود. UI و MCP با همان image ID ثبت‌شده در DI.7-C سالم بودند. تغییر محلی deploy نشد. آزمون‌های `test_dynamic_relationship_registry.py`، `test_dynamic_relationship_contract.py` و `test_semantic_execution.py` مجموعاً ۵۲ موفق داشتند.

### مبنای نسخه و مسیر اجرا

- Checkout: شاخهٔ `nexusops-v1`، commit `17dc116cd2930b02e3ba6afd753e69885fa9e3f2`، همگام با `origin/nexusops-v1` هنگام بررسی؛ working tree از قبل شامل تغییرات محلی DI.7 بود و حفظ شد.
- UI و MCP: هر دو healthy و روی image مشترک `nexusops-app:di7-replay-local`، image ID برابر `sha256:bc53567e1843bc98e42ccfb9ba9676722eb5097d80cb78dea8b0119b1a75f7d7`؛ label revision تصویر `205d3b64df770aca55816e5809ccafc50e5cb520` است. این label با HEAD checkout برابر نیست، اما fingerprint محتوای فایل‌های مربوط به MCP، رجیستری رابطه و قراردادهای تحلیلی در UI/MCP با checkout یکسان بود (برای کنترلر، پایان‌خط‌ها normalize شدند). mismatch مؤثری در فایل‌های لازم برای این بررسی مشاهده نشد.
- Endpoint واقعی MCP: `https://mcp-tls:8443/mcp`. discovery احرازشده روی HTTPS ابزار `nexusops_v1_read(payload, remaining, seconds)` و `nexusops_v1_controller(payload)` را نشان داد. مقدار credential بررسی یا چاپ نشد.
- محدودیت قرارداد فعلی: `controller_request()` در `tools/agent/v1_controller_mcp.py` تنها شناسه‌های `course_witness` و `witness_market_skill` را برای operation رابطه می‌پذیرد؛ این دو رابطهٔ ثابت‌اند. هر شناسهٔ رابطهٔ پویای دیگر پیش از اجرای کنترلر رد می‌شود. در نتیجه MCP controller فعلی مسیر اجرای رابطهٔ پویا را ارائه نمی‌کند، حتی اگر بعداً قراردادی فعال شود.
- مسیر Elasticsearch فعال UI: `https://nexusops-es01:9200` با کاربر سرویس `nexusops_ui`. سه گره روی image `docker.elastic.co/elasticsearch/elasticsearch:9.5.5`، image ID `sha256:13b4a40bb095774f5fda635e45fd5677cc6a26565e42b24997b0c72b88e75984` و وضعیت `running/healthy` بودند. n8n روی image `docker.n8n.io/n8nio/n8n:2.45.6`، image ID `sha256:45edf89655fd66dd55ea9336c1791ad14777599fdbf6c5aec6db583ede99a40b` بود؛ در این بررسی workflow تغییر نکرد.

### Registry و نبودن نامزد معتبر

- تنها قرارداد پویای فعال، `nexusops_di7_test_real` نسخهٔ `1.0.0` با digest `073ec85126727956816fbd9a18dab84209a884a24041c154d652d32dd77ea8ab` است. طبقه‌بندی آن `real`، grain آن «One observed test service identity»، فیلد داده‌ای آن `record_id`، عملیاتش `retrieve` و `count`، و فهرست روابطش خالی است.
- جست‌وجوی محدود و کامل Registry، صفر `relationship_active_pointer` برگرداند. بنابراین relationship ID، نسخه، قرارداد endpointها، cardinality، duplicate policy و unmatched policy فعال برای بررسی وجود ندارد.
- نامزد قراردادی معتبری میان دیتاست آزمایشی و دیتاست عملیاتی موجود احراز نشد. `record_id` در دیتاست آزمایشی شناسهٔ یک هویت سرویس آزمایشی است؛ `record_id` در `student_outcomes_synthetic_iran_ce` شناسهٔ سند پیامد دانشجو است. برابری نام فیلد، کلید مشترک یا معنای join را ثابت نمی‌کند. دیتاست آزمایشی نیز `program_id` یا `course_id` ندارد تا با کاتالوگ برنامه/درس تطبیق معنایی داشته باشد. هیچ query داده‌ای برای جست‌وجوی تطابق احتمالی اجرا نشد.

### آزمون منفی و گام لازم

Fixture موجود با Registry خالی، شناسهٔ رابطهٔ ثبت‌نشده را با `invalid_request`، `requests=0` و صفر analytical data reads رد کرد؛ تنها بررسی metadata رجیستری در fixture انجام شد. در محیط زنده هیچ relationship call ساخته نشد.

برای بازکردن DI.7-E ابتدا باید یک قرارداد دادهٔ پویا با کلید اتصال مستند و معنای مشترک واقعاً در دادهٔ یک دیتاست ثبت‌شده وجود داشته باشد. سپس مالک باید relationship contract مستقل شامل دو endpoint، کلیدهای دقیق، grain، cardinality، سیاست duplicate و unmatched را review و approve کند و نسخه‌اش را فعال سازد. پس از آن MCP controller باید به‌طور محدود و امن امکان resolve کردن همین قراردادهای dynamic فعال را داشته باشد؛ اکنون allowlist آن‌ها را رد می‌کند. تا پیش از تحقق این پیش‌نیازها نباید relationship اختراع یا فعال شود.

هیچ کد، قرارداد، داده، role، index، mapping، alias، سرویس یا workflowای در این بررسی تغییر نکرد. این رکورد محلی است و commit/push انجام نشد، چون checkout تغییرات محلی DI.7 از پیش داشت. **Stage 3 باز می‌ماند تا یک positive live dynamic relationship از MCP با نتیجهٔ مستقل Elasticsearch پذیرفته شود.**
