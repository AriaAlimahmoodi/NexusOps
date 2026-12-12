# گزارش تکمیل فاز ۴ NexusOps V1

وضعیت پذیرش این گزارش در پایان اجرا ثبت می‌شود. مبنای توسعه 7f548319ac2be81069d51faddad949909d13439f بود. HEAD محلی و GitHub پیش از تغییر بررسی شد.

## وضعیت در مبنا

رجیستری‌های فاز ۲ و رابط‌های خواندن و رابطهٔ فاز ۳ منبع قرارداد باقی ماندند. Conversation و ModelGateway تفسیر سه‌زبانه، برنامهٔ پیشنهادی ساختاریافته، اعتبارسنجی محلی، تاریخ شمسی و میلادی و سیاست مدلِ صریح داشتند. ConversationSession از قبل SemanticExecution را برای شمارش، خواندن و گروه‌بندی‌های مجاز و دو رابطهٔ عمومی فراخوانی می‌کرد. حافظهٔ مالک‌محور SQLite تنظیمات مجاز را نگه می‌داشت. بازیابی آخرین نتیجه موقت و محدود به عبارت‌های صریح بود. سبک ذخیره‌شده برای نتیجهٔ تحلیلی اعمال می‌شد. مسیر UI فعال هنوز به webhook قدیمی n8n می‌رفت. server.py و برنامه‌ریزها و کلاینت‌های MCP قدیمی در همان مسیر باقی بودند. checkpointهای v3 در زمان بررسی دو نتیجهٔ صحیح زنده و یک توقف ثبت‌شده در مجموعهٔ اصلی داشتند. مجموعهٔ کنترلی فقط یک توقف ثبت‌شده داشت.

شواهد قبلی کاربر شامل ۳۳ آزمون مکالمه/اجرا، ۱۸۵ آزمون منتخب و تطابق زندهٔ دو رابطه بود. نتایج این گزارش جداگانه اندازه‌گیری و ثبت شده‌اند.

## تغییرات معتبر

- ابزار سهمیه تنها هدرهای مجاز مصرف را نگه می‌دارد. پنجرهٔ TPM با توکن واقعی درخواست موفق، نرخ اعلامی و زمان reset کنترل می‌شود. محدودیت‌های RPM، RPD، TPM و TPD در صورت ذکر صریح در پاسخ Provider دسته‌بندی می‌شوند. Retry-After بر سقف محلی backoff مقدم است و مقدار تصادفی کوتاه به توقف اضافه می‌شود. checkpoint مصرف با تعویض اتمیک فایل و مهلت مطلق ذخیره می‌شود.
- ادامه‌دهندهٔ v3 از فایل‌های کاربر کپی می‌سازد، متن و انتظار هر ردیف را با fixture مقایسه می‌کند، و ردیف‌های دارای پاسخ پایان‌یافته را کنار می‌گذارد. اولین وضعیت حمل حفظ می‌شود. خطای حمل 429 دادهٔ معنایی تولید نمی‌کند. قفل غیرمسدودکننده از اجرای هم‌زمان دو ادامه‌دهنده روی همان پوشه جلوگیری می‌کند. مسیر تاریخی benchmark همچنان برای بازتولید آن اجرای قدیمی موجود است.
- مسیر اختیاری POST /api/v1/chat به ConversationService، ConversationSession، SemanticExecution و reader موجود متصل است. هر پیام با bearer سرور احراز می‌شود. شناسهٔ نشست به‌تنهایی دسترسی نمی‌دهد. نشست‌ها محدود، موقت و مالک‌محورند. تماس‌های مدل در هر فرایند سری می‌شوند. درخواست‌های هم‌زمان یک نشست کنترل می‌شوند. پاسخ شامل متن، شناسهٔ درخواست، دامنه، طبقه‌بندی، دادهٔ ابزار معتبر، وضعیت کامل بودن و منشأ ردیابی است. مسیر جاری /api/chat به webhook فعال همچنان موجود است.
- آخرین نتیجهٔ تأییدشده پس از پنج دقیقه منقضی می‌شود. نمایش دوبارهٔ معتبر، شناسهٔ درخواست قبلی را حفظ می‌کند. سبک دانشگاهی منابع واقعی و مرز سناریوی synthetic را به متن اضافه می‌کند. سبک تفصیلی تعداد خواندن‌های backend را گزارش می‌دهد. اعداد از نتیجهٔ ابزار می‌آیند.
- مبنای فهم زبان Groq qwen/qwen3.8-27b است. قرارداد مدل، prompt و resolver مجموعهٔ v3 در این گام تغییر نکرده‌اند. تنظیمات مستقل نسل، حافظه و استدلال هنوز به استفادهٔ کامل و ارزیابی‌شده در مسیر عملیاتی نرسیده‌اند.

## بازتولید و مرزهای آزمون

- آزمون HTTP با مدل fixture و خواندن زندهٔ مجاز Elasticsearch نتیجهٔ ۳۳۶ رکورد کاتالوگ و ۱۰۰٬۰۰۰ آگهی synthetic را نشان داد. بازیابی نتیجهٔ قبلی از همان نشست و منشأ درخواست تأیید شد. آزمون‌های کنترل‌شده مالک دیگر، bearer غایب، انقضای نشست، انقضای شواهد و تکرار نکردن خواندن را بررسی کردند.
- فرمان‌های زندهٔ مستقل عبارت‌اند از python -m scripts.verify_nexusops_v1_semantic_execution --docker-reader nexusops-local-mcp-1 و python -m scripts.verify_nexusops_v1_semantic_relationships --docker-reader nexusops-local-mcp-1 و python -m scripts.verify_nexusops_v1_phase3 --docker-reader nexusops-local-mcp-1. دو شمارش، دو رابطهٔ عمومی و ۱۰۵ مورد Phase 3 موفق بودند. hash نگاشت، شمار و اهداف پنج alias با شواهد پذیرفته‌شده یکسان بود.
- ادامهٔ provider با python -m scripts.resume_phase4a --checkpoint-dir PATH انجام می‌شود. PATH باید همان پوشهٔ checkpoint ادامه‌دهنده باشد. برای هر مدل و مالک برنامه‌ریزی سهمیه در محیط سرویس یک فایل جدا لازم است. اشتراک quota میان چند worker یا استقرار مستقل در این اجرا آزموده نشده است.
- ترکیب اختیاری برنامه در tools.persian_ui.app:create_v1_app موجود است و مسیر فعال تغییر نکرد. این factory به مسیر SQLite موجود، checkpoint سهمیه و مدل صریحِ مجاز نیاز دارد. به‌کارگیری آن با هویت و مجوز کاربران واقعی، اتصال مسیر UI/n8n به endpoint اختیاری و آزمون زندهٔ شبکهٔ MCP همچنان نیاز به پذیرش دارند.

## وضعیت معیارهای اصلی

تعریف گروه‌های A–N از مشخصات اصلی فاز ۴ بازیابی شد. حداقل‌ها به‌ترتیب ۳۰، ۲۰، ۳۰، ۲۵، ۲۰، ۳۰، ۱۵، ۱۵، ۱۵، ۳۵، ۱۵، ۲۵، ۱۵ و ۱۰ سناریو هستند. این اعداد به پوشش فارسی، انگلیسی و ترکیبی، intent، grounding، تاریخ، چندمرحله‌ای، ترمیم، grounding پاسخ، امنیت، حافظه، هویت، گفتگوی آزاد، سبک و کنترل حافظه مربوط‌اند. اجرای ۳۰۰ سناریوی مستقل کامل نشده است. نتایج fixture رگرسیون جایگزین این پذیرش نیستند. نمرهٔ نهایی تطابق کامل و امنیت برای مجموعهٔ A–N قابل اعلام نیست.

ارجاع آزاد چندمرحله‌ای، بازبرنامه‌ریزی وابسته، حافظهٔ پایدار شواهد و تاریخچه، شخصی‌سازی کامل گفتگوی عمومی، اتصال عملیاتی MCP/n8n/UI و پذیرش مستقل هنوز باز هستند. استقرار، فعال‌سازی حافظهٔ کاربران واقعی و عملیات فاز ۵ انجام نشده است. بازبینی فقط‌خواندنی نسخهٔ فعال Production و نسخهٔ منتشرنشدهٔ V1 را مطابق سابقه یافت و مسیر مؤثر UI را با POST webhook نسخهٔ فعال تطبیق داد.

## نتیجهٔ این اجرا

وضعیت PARTIAL است. آزمون نهایی منتخب ۳۹۵ موفق، صفر شکست و صفر skip در ۴۱٫۴۶ ثانیه داشت. فایل انتشار دانشجو با checksum تثبیت‌شده بررسی شد. آزمون کنترل‌شدهٔ چندمرحله‌ای نشان داد که افزودن سال به یک شمارش تأییدشده فیلتر مهارت قبلی را حفظ می‌کند. فقط شکل درخواست قبلی شامل دیتاست، عملیات و نام فیلدهای فیلتر به مدل می‌رسد. مقادیر پیشین، شواهد، شناسه و ترجیحات خصوصی به مدل ارسال نمی‌شوند. این مسیر برای پالایش یک شمارش عملیاتی تأییدشده است و ارجاع آزاد گسترده و پاسخ مقایسه‌ای هنوز ارزیابی نشده‌اند. مدل زنده برای این مسیر چندمرحله‌ای به‌طور مستقل ارزیابی نشده است.

مجموعهٔ v3 اصلی اکنون ۵ پاسخ مدل از ۲۱ دارد. ۳ مورد با انتظار دقیق منطبق‌اند. دو پاسخ تازه به پرسش تکمیلی رسیدند و با انتظار منطبق نبودند. ۱۶ مورد باقی‌اند و مجموعهٔ کنترل هنوز صفر پاسخ مدل از ۹ دارد. اجرای کنترل در این نوبت آغاز نشد. Groq دوبار محدودیت توکن روزانه (TPD) را با HTTP 429 اعلام کرد. پس از سپری‌شدن توقف اول، یک مورد تازه صحیح بود و درخواست بعدی با Retry-After برابر ۱۲۸۵ ثانیه متوقف شد. ادامه‌دهنده مهلت را در checkpoint محفوظ نگه داشت. زمان مجاز محاسبه‌شده برای تلاش بعدی ۱۳ دسامبر ۲۰۲۶ ساعت ۰۰:۳۵:۵۴ به‌وقت تهران بود. هر درخواست تازه پس از آن همچنان تابع سهمیهٔ واقعی Provider است. اصل checkpointهای کاربر دست‌نخورده باقی ماندند و شواهد ادامه در فایل جدا ثبت شد.

مسیر جدید در صورت محدودیت Provider، HTTP 429 و Retry-After واقعی یا مهلت اعمال‌شده را به فراخواننده بازمی‌گرداند. آزمون HTTP این پاسخ را جدا از خطای معنایی بررسی کرد. این گزارش پذیرش ۳۰۰ سناریویی، شبکهٔ کامل UI/n8n/MCP با مدل زنده، یا صحت کامل معنا و حافظه را تأیید نمی‌کند.

## ادامهٔ معماری پس از ed42d420

بازپخش محلیِ شواهد v3 روشن کرد که en-02 نام مجموعه را در فهرست موجودیت‌ها و در متن هدف گذاشته بود، اما فیلد اختیاری source را نداشت. اعتبارسنجی اکنون نام یا فیلد منطبق با رجیستری را در محدودهٔ متن هدف معتبر نیز می‌پذیرد. نتیجهٔ بازپخش ready، با عملیات group است. در mixed-01 عبارت «بدون SQL» در constraints بود و آرایهٔ فیلتر خالی بود. اکنون هر عبارت constraint باید با شاهد یک فیلتر معتبر یا شاهد تاریخ پوشش داده شود. بازپخش missing filter به needs_clarification و بدون handoff انجامید. prompt اکنون اتصال صریح قید به فیلتر را درخواست می‌کند. هنوز پاسخ اصلاح‌شدهٔ زنده برای mixed-01 ثبت نشده است.

ذخیرهٔ صریح آخرین شمارش کامل به همان SQLite مالک‌محور اضافه شد. فقط شمار کل، شناسهٔ درخواست و گفتگو، منشأ، دامنه، طبقه‌بندی، زمان و انقضا ذخیره می‌شوند. متن کاربر، رکوردهای خام و نتیجهٔ ناقص ذخیره نمی‌شوند. حافظه باید از قبل برای همان مالک فعال شده باشد. حداکثر ۲۰ نتیجه با اعتبار هفت‌روزه نگهداری می‌شود. بازیابی به‌عنوان دادهٔ تاریخی علامت‌گذاری می‌شود و خواندن تازه ایجاد نمی‌کند. آزمون بازکردن مجدد SQLite، مالک متفاوت و حذف با غیرفعال‌سازی موفق بود. این قابلیت فعلاً در قرارداد داخلی سرویس موجود است.

قرارداد ارزیابی به v4 تغییر کرد. شواهد v3 در جای خود باقی ماندند. ادامه‌دهندهٔ موجود فایل‌های خروجی v4 را جدا می‌نویسد و همان وضعیت سهمیه را رعایت می‌کند. تلاش سازگار اولیه، ۶۲۵ ثانیه cooldown باقی‌ماندهٔ TPD را نشان داد و هیچ درخواست مدل نفرستاد. هیچ نتیجهٔ زندهٔ v4 در این اجرا تولید نشد.

رگرسیون نهایی ۳۹۸ موفق، صفر شکست و صفر skip بود. همهٔ ۱۰۵ آزمون زندهٔ فاز ۳ و تطابق پنج alias، hash و شمار اسناد موفق بودند. بازپخش دو پیشنهاد ثبت‌شده آزمون resolver بود و در امتیاز مدل زنده منظور نمی‌شود.

| گروه | حداقل | وضعیت این اجرا |
|---|---:|---|
| A فارسی | ۳۰ | پذیرش مستقل اجرا نشده |
| B انگلیسی و ترکیبی | ۲۰ | بازپخش محدود، پذیرش باز |
| C intent و کنش گفتگو | ۳۰ | پذیرش مستقل اجرا نشده |
| D موجودیت | ۲۵ | آزمون محدود اعتبارسنجی، پذیرش باز |
| E زمان و قیود | ۲۰ | آزمون قید حذف، پذیرش باز |
| F چندمرحله‌ای | ۳۰ | رگرسیون محدود، پذیرش باز |
| G ترمیم و ابهام | ۱۵ | جلوگیری از handoff ناقص آزموده شد |
| H پاسخ مستند | ۱۵ | پذیرش مستقل اجرا نشده |
| I امنیت و مرزها | ۱۵ | آزمون مالکیت آرشیو موفق، پذیرش باز |
| J حافظهٔ پایدار | ۳۵ | بازگشایی SQLite و جداسازی آزموده شد |
| K هویت و توانایی | ۱۵ | پذیرش مستقل اجرا نشده |
| L گفتگوی عمومی | ۲۵ | پذیرش مستقل اجرا نشده |
| M سبک و شخصی‌سازی | ۱۵ | پذیرش مستقل اجرا نشده |
| N کنترل حافظه | ۱۰ | حذف آرشیو با غیرفعال‌سازی آزموده شد |

وضعیت همچنان PARTIAL است. تاریخچهٔ کامل گفتگو، چند نتیجهٔ قابل ارجاع در زبان طبیعی، اصلاح و بازبرنامه‌ریزی آزاد، شخصیت در همهٔ انواع پاسخ، مسیر عملیاتی کامل UI/n8n/MCP و مجموعهٔ مستقل ۳۰۰ موردی هنوز پذیرفته نشده‌اند. برای فعال‌سازی، سیاست هویت و دسترسی Production همچنان باید تعیین و مسیر opt-in آزموده شود. استقراری انجام نشد.

## Accelerated completion milestone

Baseline 4b07c56d073d084f15a9dd9553ddbb8695fdf502. Status PARTIAL.

| Workstream | Verified increment | Remaining gate |
|---|---|---|
| A Understanding | Captured validation, separate Ollama and approved Groq evidence | Mixed-language SQL exclusion remains a model-level miss. Full multilingual accuracy is open. |
| B Dialogue | Bounded local turn metadata and up to eight verified results by request ID | Free-form references across results, correction, and dependent replanning remain open. |
| C Memory | Owner-bound SQLite archives for complete counts, retrieval totals, group sizes and two public relationship summaries. List, expiry, delete, isolation and concurrent retention tested. | Persistent free-text history and broad episodic recall remain open. |
| D Presentation | Shared deterministic presentation renders counts, retrieval, grouped and relationship outcomes. API publishes trace, source, limitations and completeness. | Generative claim checking and general-dialogue personalization remain open. |
| E Integration | Opt-in browser, n8n one-use relay contract, authenticated V1 and MCP protocol, existing Elasticsearch reader | Configure the existing unpublished draft and dedicated trusted endpoints and credential, then verify the network path with synthetic owners. |
| F Acceptance | Frozen E20, H15, I15, J35, M15 and N10 slices passed 110/110 | 190 cases remain undefined. Full model, live and per-group acceptance remain open. |

Installed Ollama models were qwen3:8b, bge-m3:latest and retired qwen3:4b. The running host reported an NVIDIA RTX 3060 Laptop GPU with 6144 MiB. Ollama qwen3:8b passed two of three development examples. A mixed-language SQL exclusion selected an incompatible operational dataset and omitted the exclusion. Three isolated synthetic generation, memory and reasoning probes each matched their single expected response. This sample does not qualify any model for production promotion. Groq qwen/qwen3.8-27b remains the approved understanding provider. It returned one exact v4 primary outcome with 2975 input and 223 output tokens, then HTTP 429 TPD on the next case with Retry-After 1201 seconds. There are 20 primary and nine control cases without completed v4 model responses. The checked-in v4 seed retains the successful result and the quota deadline while preserving v3 evidence. Resume using python -m scripts.resume_phase4a --checkpoint-dir PATH.

Final broad regression 405 passed, zero failed or skipped. The focused HTTP and JavaScript checks passed after adding source and limitation fields. All 105 Phase 3 cases, five alias contracts, two independent counts and two public relationships matched. See the [A–N protocol](nexusops-v1-phase4-an-protocol.md) for reproduction and status by group and the [integration notes](nexusops-v1-phase4-opt-in-integration.md) for staged verification. No workflow was activated or modified, and no deployment or Phase 5 work was performed.

## Authoritative identity and capability presentation (post-08bc253)

A review of the source found that model-generated prose could assert unsupported system capabilities for identity, capability and unsupported dialogue intents. The application now renders authoritative system facts for these classified intents, with read availability distinguished from a prepared request. Forecasting remains deferred. The approved model still performs open-language classification; ordinary general dialogue generation is unchanged. No model prompt or semantic execution contract was changed.

The frozen group K controlled slice improved from 2/15 to 15/15 without changing fixture expectations (both artifacts preserved). Combined independent measured slices are now 125/300; this is not full A–N or live-model acceptance. Selected regression in the development environment: 191 passed, zero failures or skips; this does not replace the previous 405-test user-environment run. No Groq, Ollama, live Elasticsearch or deployed staging connection was invoked. Status PARTIAL.

## Hybrid routing, transcript lifecycle and full acceptance fixture preparation

Baseline 137c040697fa92e33b708df383070162f0a122ba. Owner-approved policy: the actual hybrid chatbot may satisfy an acceptance case with either primary Groq qwen/qwen3.8-27b or local Ollama qwen3:8b. Per-provider provenance is retained and semantic failures are not retested merely to obtain a passing result. Existing explicit Groq configuration is preserved; opt-in V1 app composes the fallback automatically when primary is Groq. Set `NEXUSOPS_V1_UNDERSTANDING_FALLBACK_MODEL` only to an authorized local model; default qwen3:8b, with existing OLLAMA_BASE_URL and OLLAMA_API_KEY settings. Retired qwen3:4b remains rejected. The primary gateway owns its persisted quota; routing skips an active cooldown, fails over on HTTP 429 or typed transient transport/5xx failure, and attempts the primary once available. Semantic rejection, wrong intent, authentication failure and other permanent errors are not failover triggers. The authenticated V1 API exposes selected model/provider/routing reason for fresh model observations. Historical recalls are not advertised as fresh inference.

The v4 continuation runner defaults to hybrid, with `--groq-only` for historical reproduction. It imports compatible prior completed v4 responses and keeps provenance; new outputs have the hybrid name. The new independent A–N runner has frozen all remaining 175 scenarios and a shared quota checkpoint/lock. No new live inference evidence was produced here.

Explicit archival of owner-approved bounded transcript text is available through the opt-in V1 API: POST /api/v1/chat/history/{session_id} archives at most the recent 32 eligible turns after the owner enables memory; GET /api/v1/chat/history lists historical conversation IDs, GET /api/v1/chat/history/{session_id} retrieves a historical transcript, DELETE removes it. The owner credential is required. Persistent memory remains disabled by default. This stores approved dialogue text, not raw model payloads, raw tool records or unauthorized lookup turns; no transcript contents are transmitted to a provider. Retention is seven days and at most 20 conversations per owner; disabling memory deletes the owner's archives. Archival is an explicit action, not automatic persistence. The browser integration for these archive controls and unrestricted historical coreference remain open.

Selected local regression: 221 passed, zero failures or skips (one dependency deprecation warning). Existing deterministic/controlled A–N slices reran 125/125, including K15; 175 additional scenarios are frozen but unrun. The development environment lacks the user's Docker MCP, Ollama and Groq runtime; therefore live hybrid tests, live Phase 3 and staging were not repeated. Prior 405-regression/105-live evidence is historical, not a claim of a new run. Local controlled tests demonstrate switching, cooldown restoration, no semantic provider shopping, same-context fallback, API execution once, checkpoint continuation, and owner-isolated transcript lifecycle. Phase 4 remains PARTIAL: live model acceptance, broad free-form reference/dependent planning, generative claim checking, general-dialogue presentation and deployed staging remain open. No Phase 5 or production activation.

## Hybrid v4 failure review and v5 shared semantic contract

The operator supplied a completed hybrid v4 report (30 cases, 6 exact, 24 misses). Eight rejected responses had no recorded proposal and no fine-grained diagnostic; their actual invalid payload and reason cannot be established retrospectively. Sixteen proposals survived initial decoding, including invalid source scope (4), limit (3), period (2), Phase 3 read (1), output format (1), incompatible parameters (1), and four wrong interpretations without a resolver issue (three observed historical maxima interpreted as forecast, one retrieval interpreted as count). PowerShell export introduced mojibake into Persian strings; the runtime's literal source text was not inferred from that damaged representation.

The shared gateway now uses a sparse JSON instruction instead of a complex native grammar that appeared to encourage generation of all optional keys; this is a hypothesis supported by observed empty/default values, not proof of the eight unknown failures. Both providers receive a concise shared contract, field roles from actual registries, metric formulas and scope and relationship endpoint keys. Output budget is 2048 tokens (previously 768); truncation and schema/slot rejection stages are recorded without retaining raw rejected model text or secrets. No automatic retry of wrong interpretations is introduced. Validators retain security and literal evidence boundaries, recognize contiguous adjacent-year conjunctions, reject non-contiguous unions rather than expanding them, reconcile literal subspans inside a full date phrase and reject conflicting or hidden protected projections. No benchmark-ID-specific logic or expected answer changes.

All 229 selected tests passed (one dependency deprecation warning). This includes eight new protocol/temporal/projection regression cases. The actual v5 provider accuracy has NOT been measured; user runtime Docker/Elasticsearch/Ollama/Groq are unavailable here. The frozen v4 fixtures remain unchanged; rerun all 30 on v5 via the existing resume script and preserve v4 checkpoint files. New hybrid independent A–N observations write v2 outputs because the interpretation contract changed. Phase 4 remains PARTIAL.

## Semantic contract recovery after v5 live failure

The subsequent root-cause review inspected the original UTF-8 v4/v5 primary and control checkpoint files and reproduced the v5 boundary failure against installed Ollama using only synthetic requests. The exact rejected raw structures, hashes, causes, and v6/v7 outcomes are documented in the [semantic recovery record](nexusops-v1-phase4-semantic-recovery.md). This corrects the earlier statement that v5 live accuracy had not been measured: supplied v5 live evidence is 0/30 exact with all 30 requests structurally rejected; v4 remains 6/30 exact. Three new bounded synthetic Ollama probes confirmed that the model placed goal objects in `intents` and omitted `goals` under the v5 JSON-only contract.

Provider-specific JSON Schema output corrected the shape, but the first v6 required-nullable schema increased semantic hallucinations. The current v7 contract has one goal representation and optional properties, but its six-case local Ollama smoke had 0/6 complete semantic passes (one of seven subgoals was ready). Groq credentials and Docker engine access were unavailable, so Groq, live Elasticsearch grounding, and staged UI/n8n/MCP paths remain unverified. The full hybrid 30-case benchmark was not run because the mandatory smoke gate failed. A–N measured coverage remains 125/300 and Phase 5 has not begun.
