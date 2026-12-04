# بررسی آمادگی پیش از توسعهٔ نهایی NexusOps — ۴ دسامبر ۲۰۲۶

دامنهٔ این بررسی، شاخهٔ پیش‌فرض `nexusops-development` و شواهد پذیرش ثبت‌شده تا ۴ دسامبر ۲۰۲۶ است. کاربر مقصد استقرار را همین PC ویندوز، فقط محلی تعیین کرد. بنابراین انتشار عمومی، دسترسی شبکهٔ بیرونی و TLS ورودی اینترنتی خارج از دامنهٔ این پذیرش است.

## جمع‌بندی

| مرحله | وضعیت | نتیجه |
|---|---|---|
| ۱. تثبیت مخزن و نسخه | بسته | شاخهٔ پیش‌فرض `nexusops-development` است؛ tree شاخه `node_modules` tracked ندارد؛ lockfileها، README و قرارداد انتشار موجودند؛ CI روی SHA مشخص موفق است. |
| ۲. قابلیت‌های محصول | بسته با محدودیت پذیرفته‌شده | State پایدار رابط فارسی، قراردادهای Registry/Preflight و مسیرهای اصلی محصول شواهد قبولی دارند. Correlation runtime UI→trace→MCP تأیید شد؛ n8n کانتینری برای همان trace لاگ هم‌بسته‌ای ارائه نکرد. |
| ۳. زیرساخت و استقرار محلی | جداسازی Development پذیرفته؛ reboot باز | اجرای Dev با project/image/volume/port/secret مستقل روی همین PC تأیید شد؛ Local Production بدون تغییر ماند و شمارش فارغ‌التحصیلان ۱۲۵۶ بود. بازیابی خودکار پس از reboot هنوز آزموده نشده است. |
| ۴. پذیرش نسخهٔ نهایی | بیشتر آزمون‌های محلی پذیرفته؛ Release نهایی باز | CI، E2E واقعی و synthetic، restart/recovery سرویس‌ها، حفظ Session و هم‌زمانی در Session واحد Compose موفق‌اند. Release Manifest نسخهٔ نهایی و tag انتشار هنوز ایجاد نشده‌اند. |

## شواهد بسته‌شده

- شاخهٔ پیش‌فرض مخزن `nexusops-development` است و `main` به‌عنوان تاریخچه نگه داشته شده است.
- بررسی tree روی SHA شاخهٔ توسعه: `TRACKED_NODE_MODULES_COUNT=0`.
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

**باز: راه‌اندازی خودکار پس از reboot ویندوز.** جداسازی Development در commit `5f3ea72d1302d92f08c406c8e4b5d087e28b6a39` پیاده‌سازی و روی همین PC پذیرفته شد. کانتینرهای Development برچسب project برابر `nexusops-dev` داشتند و از image `nexusops-dev-app`، پورت‌های 28018/25678 و volumeهای با پیشوند `nexusops-dev_` استفاده کردند. volumeهای Local Production پیشوند `nexusops-local_` داشتند؛ اشتراک volume صفر بود. Elasticsearch محیط Dev healthy شد و ایندکس دادهٔ پروژه‌ای نداشت. شمارش فارغ‌التحصیلان در Production همچنان ۱۲۵۶ ماند و شناسهٔ کانتینرهای در حال اجرای Production تغییر نکرد. سرویس‌های Dev متوقف شدند و volumeها باقی ماندند. جزئیات در `deploy/docker/acceptance-2026-12-04.fa.md` ثبت شد.

برای دامنهٔ local-only، هیچ endpoint پروژه روی شبکهٔ بیرونی منتشر نمی‌شود؛ TLS ورودی اینترنتی و secret manager ابری لازم نیست. Secretهای Dev و Local Production در فایل‌های جدا و خارج از Git هستند. هنوز راه‌اندازی خودکار Docker Desktop، Local Production و Ollama پس از reboot ویندوز آزموده نشده است.

**معیار بستن:** در حالی که Local Production با restart policy فعال و Docker Desktop برای شروع در ورود کاربر تنظیم شده است، ویندوز reboot شود. پیش از هر اجرای دستی Compose، وضعیت Docker Desktop، کانتینرهای Production، UI/n8n، MCP/Elasticsearch و Ollama ثبت شود. یک درخواست چت موفق و شمارش دادهٔ Production پس از boot تأیید شود. secretها نباید در خروجی گزارش یا لاگ چاپ شوند.
### ۴. پذیرش نسخهٔ نهایی

**باز: Release Manifest و tag.** CI روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` موفق است و پذیرش‌های E2E، بازیابی، restart و concurrency در Compose شواهد دارند. برای نسخهٔ واحد نهایی باید همهٔ شواهد به یک SHA کد و پیکربندی وصل شوند؛ Release Manifest و tag انتشار هنوز ثبت نشده‌اند. آزمون reboot میزبان نیز به مرحلهٔ ۳ وابسته است.

**معیار بستن:** پس از تثبیت پیکربندی و کد، CI و E2E روی همان SHA اجرا شوند؛ Release Manifest شامل SHA کد/پیکربندی، CI run، Compose و image versions/digests، شناسه و revision workflow، شناسه و hash بکاپ، hash داده‌های پذیرفته‌شده، نتایج restart/concurrency/reboot و محدودیت‌های «local-only» ثبت شود؛ سپس tag نسخه ساخته شود.

## ترتیب کارهای باقی‌مانده

1. آزمون راه‌اندازی خودکار Docker Desktop، Local Production و Ollama پس از reboot ویندوز؛ حفظ دامنهٔ loopback-only و TLS داخلی.
2. تثبیت SHA کد/پیکربندی، اجرای CI و E2E روی همان revision، ساخت Release Manifest و tag.

تا بستن این موارد، استقرار محلی Compose پذیرفته شده، اما نسخهٔ محلی پایدار پس از reboot و بستهٔ Release نهایی هنوز پذیرفته نشده است.
