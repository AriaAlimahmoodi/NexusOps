# بررسی آمادگی پیش از توسعهٔ نهایی NexusOps — ۵ دسامبر ۲۰۲۶

دامنهٔ این بررسی، شاخهٔ پیش‌فرض `nexusops-development` و شواهد پذیرش ثبت‌شده تا ۴ دسامبر ۲۰۲۶ است. کاربر مقصد استقرار را همین PC ویندوز، فقط محلی تعیین کرد. بنابراین انتشار عمومی، دسترسی شبکهٔ بیرونی و TLS ورودی اینترنتی خارج از دامنهٔ این پذیرش است.

## جمع‌بندی

| مرحله | وضعیت | نتیجه |
|---|---|---|
| ۱. تثبیت مخزن و نسخه | بسته | شاخهٔ پیش‌فرض `nexusops-development` است؛ tree شاخه `node_modules` tracked ندارد؛ lockfileها، README و قرارداد انتشار موجودند؛ CI روی SHA مشخص موفق است. |
| ۲. قابلیت‌های محصول | بسته با محدودیت پذیرفته‌شده | State پایدار رابط فارسی، قراردادهای Registry/Preflight و مسیرهای اصلی محصول شواهد قبولی دارند. Correlation runtime UI→trace→MCP تأیید شد؛ n8n کانتینری برای همان trace لاگ هم‌بسته‌ای ارائه نکرد. |
| ۳. زیرساخت و استقرار محلی | بسته برای استقرار محلی همین PC | تفکیک Development/Local Production و reboot خودکار ویندوز پذیرفته شدند؛ بعد از ورود، سرویس‌ها سالم، شمارش‌ها ثابت و چت زنده موفق بود. |
| ۴. پذیرش نسخهٔ نهایی | شواهد پذیرش کامل؛ tag انتشار باقی است | CI روی commit حاوی Release Manifest موفق است؛ E2E، هم‌زمانی، بازیابی و reboot میزبان پذیرفته شده‌اند. تنها اقدام باقی‌مانده ساخت tag تاییدشده است. |

## شواهد بسته‌شده

- شاخهٔ پیش‌فرض مخزن `nexusops-development` است و `main` به‌عنوان تاریخچه نگه داشته شده است.
- بررسی tree روی SHA شاخهٔ توسعه: `TRACKED_NODE_MODULES_COUNT=0`.
- Release Manifest محلی در `docs/releases/nexusops-local-2026-12-05.fa.json` ثبت شد؛ commit آن `b4e461af45d0c1a3d89fbe118db5ad69cda1ec09` است.
- CI روی همان commit حاوی Manifest با run `47422114475` و نتیجهٔ `success` پایان یافت. آزمون‌های Runtime روی کد/پیکربندی `4d8443a36db22f7636608f1f4c1dac5520603a40` انجام شدند؛ مقایسهٔ GitHub نشان می‌دهد تغییرات تا commit حاوی Manifest فقط مستندات بوده‌اند و کد/پیکربندی Runtime تغییر نکرده است.
- Python با lockfile دارای hash و n8n با `package-lock.json` تثبیت شده‌اند؛ README، ساختار مخزن و `docs/release-contract.fa.md` موجودند.
- GitHub Actions run `47357194436` روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` با نتیجهٔ موفق پایان یافت؛ job کامپایل و تست‌ها موفق بودند.
- State رابط فارسی بین چند process و پس از restart با commit `a535a583d1a067f977b3a522f915e00702474833` پذیرفته شده است.
- Compose فعلی portهای UI و n8n را فقط روی loopback ویندوز منتشر می‌کند؛ MCP و Elasticsearch port بیرونی ندارند. ارتباط n8n/MCP/UI با Elasticsearch در شبکهٔ داخلی Compose با TLS تأییدشده انجام می‌شود.
- Ollama روی میزبان ویندوز و GPU باقی می‌ماند.
- دادهٔ فعال Elasticsearch با backup شناسهٔ `nexusops-es-20261204T110048Z-de281def` بازیابی و با SHA-256، mapping، تنظیمات، شمارش و aliasها تطبیق داده شد. نتیجه `overall=PASS` بود.
- شش alias واقعی به‌صورت افزایشی اضافه شدند و aliasهای synthetic تغییر نکردند.
- اجرای پس از restart Compose: `nx-8` شمارش ۱۲۵۶ فارغ‌التحصیل synthetic، `nx-9` سهم ماهانهٔ Python در JobVision برابر ۶٫۱۷٪ و ۶٫۲۳٪، و `nx-10` تحلیل همسویی دروس را با موفقیت برگرداند.
- پس از restart Compose، دو درخواست از یک Session تازهٔ n8n موفق شدند: شمارش فارغ‌التحصیلان و رفع ابهام C002. Session یکسان، traceهای متمایز `nx-11` و `nx-12`، پاسخ‌های بدون اختلاط و یک revision یکسان تأیید شدند. Workflow `tful5Cg4acuqsUTJ`، revision `16094e51-567f-47ea-9d71-987fd541ae68`؛ هم‌پوشانی واقعی executionها ۹۱٬۸۷۸ ms؛ verdict برابر `PASS`. گزارش جزئی در `deploy/docker/acceptance-2026-12-04.fa.md` ثبت شد.
- CI روی کد logging در commit `0c1f2116ffe804c346fd2d82fce2ca8c61cfc9fd` موفق است (run `47364576904`؛ compile و همهٔ تست‌ها موفق). این نسخه logging خطاهای Analytics را اصلاح و correlation رابط فارسی با trace n8n را ثبت می‌کند.

## موارد باز و معیار بستن

### ۱. تثبیت مخزن و نسخه

**وضعیت: بسته.** معیارهای شاخهٔ اصلی توسعه، حذف `node_modules` از tree، lockfileها، مستندات اصلی و CI روی SHA معین با شواهد بالا محقق شدند.

### ۲. تکمیل قابلیت‌های محصول

**وضعیت: بسته با محدودیت پذیرفته‌شده.** آزمون روی image بازسازی‌شدهٔ Compose با درخواست «How many synthetic graduates are there?» موفق شد: HTTP 200، پاسخ ۱۲۵۶، یک نتیجهٔ موفق و صفر خطا. شناسهٔ ارسالی و هدر بازگشتی هر دو `obs-ui-recheck-392184b846164087898e32163da930e9` بودند؛ trace برابر `nx-15` بود. لاگ UI رخداد `UI chat completed` را با همان request ID و trace ثبت کرد و رخداد `UI request completed` را برای `POST /api/chat` با HTTP 200 ثبت کرد. MCP رخدادهای `Analytics request accepted` و `Analytics request completed` را با request_id برابر `nx-15` برای `university_graduates/count` ثبت کرد؛ زمان اجرای ابزار ۱٬۲۲۸٫۵۴۷ ms بود. بنابراین correlation عملیاتی UI→trace→MCP روی این نسخه تأیید شد.

**محدودیت پذیرفته‌شده:** در بازهٔ بررسی‌شده، کانتینر n8n خط لاگ هم‌بسته‌ای با شناسه‌های این درخواست برنگرداند؛ جزئیات اجرای n8n برای trace `nx-15` مستقلاً از SQLite/API استخراج نشد. trace برگشتی UI و رخدادهای MCP شواهد اتصال مسیر هستند، اما جای گزارش جزئی execution n8n را نمی‌گیرند. برای دامنهٔ local-only، metrics و هشدار بیرونی خارج از دامنه‌اند؛ healthcheckها و JSON logs محلی موجودند.

### ۳. زیرساخت و استقرار محلی

**وضعیت: بسته برای استقرار محلی همین PC.** جداسازی Development در commit `5f3ea72d1302d92f08c406c8e4b5d087e28b6a39` پیاده‌سازی و روی همین PC پذیرفته شد. کانتینرهای Development برچسب project برابر `nexusops-dev` داشتند و از image `nexusops-dev-app`، پورت‌های 28018/25678 و volumeهای با پیشوند `nexusops-dev_` استفاده کردند. volumeهای Local Production پیشوند `nexusops-local_` داشتند؛ اشتراک volume صفر بود. Elasticsearch محیط Dev healthy شد و ایندکس دادهٔ پروژه‌ای نداشت. شمارش فارغ‌التحصیلان در Production همچنان ۱۲۵۶ ماند و شناسهٔ کانتینرهای در حال اجرای Production تغییر نکرد. سرویس‌های Dev متوقف شدند و volumeها باقی ماندند.

بازیابی پس از reboot در تلاش اول به‌علت اجرا نشدن Docker Desktop پس از ورود خودکار شکست خورد. گزینهٔ شروع هنگام ورود فعال شد و آزمون reboot تکرار شد؛ در آزمون دوم Docker Engine نسخهٔ `29.9.3` خودکار آماده شد و کانتینرهای `ui`, `mcp`, `n8n`, و `elasticsearch` همگی healthy شدند. Ollama و مدل‌های `bge-m3:latest`, `qwen3:4b` نیز آماده بودند. شمارش هشت alias فعال با baseline برابر ماند و آزمون چت trace `nx-17`، HTTP 200، یک نتیجهٔ موفق و صفر خطا ثبت کرد. گزارش‌های Runtime در `deploy/docker/acceptance-2026-12-04.fa.md` موجودند.

برای دامنهٔ local-only، هیچ endpoint پروژه روی شبکهٔ بیرونی منتشر نمی‌شود؛ TLS ورودی اینترنتی و secret manager ابری لازم نیست. Secretهای Dev و Local Production در فایل‌های جدا و خارج از Git هستند. معیارهای مرحلهٔ ۳ برای همین PC محلی محقق شدند.
### ۴. پذیرش نسخهٔ نهایی

**وضعیت: شواهد پذیرش کامل؛ tag انتشار باقی است.** Release Manifest در `docs/releases/nexusops-local-2026-12-05.fa.json` ثبت شده است. CI run `47422114475` روی commit دقیق Manifest یعنی `b4e461af45d0c1a3d89fbe118db5ad69cda1ec09` موفق شد. کد و پیکربندی نهایی با commit Runtime آزموده‌شده `4d8443a36db22f7636608f1f4c1dac5520603a40` برابرند؛ همهٔ تغییرات بعدی تا commit Manifest مستنداتی بوده‌اند.

آزمون‌های E2E روی Compose برای دادهٔ synthetic و واقعی، هم‌زمانی دو درخواست در Session واحد n8n، restart سرویس‌ها، بازیابی Elasticsearch و reboot دوم Windows موفق شدند. گزارش reboot دوم trace `nx-17`، HTTP 200، یک نتیجهٔ موفق و صفر خطا را ثبت کرد؛ شمارش‌های Elasticsearch نیز با baseline تطبیق داشتند.

**اقدام نهایی:** ساخت و push کردن tag امضادار/توضیح‌دار `local-2026.12.05` روی commit Manifest `b4e461af45d0c1a3d89fbe118db5ad69cda1ec09`. پس از تأیید tag در GitHub، مرحلهٔ ۴ بسته می‌شود.

## ترتیب کارهای باقی‌مانده

1. ساخت و push کردن tag `local-2026.12.05` روی commit Manifest پس از CI موفق.

مرحله‌های ۱ تا ۳ برای استقرار محلی همین PC بسته شده‌اند. مرحلهٔ ۴ از نظر CI، Runtime، E2E و Release Manifest تکمیل شده است؛ فقط tag نسخه باید روی commit `b4e461af45d0c1a3d89fbe118db5ad69cda1ec09` ساخته و در GitHub push شود.
