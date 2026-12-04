# بررسی آمادگی پیش از توسعهٔ نهایی NexusOps — ۴ دسامبر ۲۰۲۶

دامنهٔ این بررسی، شاخهٔ پیش‌فرض `nexusops-development` و شواهد پذیرش ثبت‌شده تا ۴ دسامبر ۲۰۲۶ است. نتیجهٔ Docker روی یک میزبان ویندوز، به‌تنهایی پذیرش Production یا انتشار عمومی محسوب نمی‌شود.

## جمع‌بندی

| مرحله | وضعیت | نتیجه |
|---|---|---|
| ۱. تثبیت مخزن و نسخه | بسته | شاخهٔ پیش‌فرض `nexusops-development` است؛ tree شاخه `node_modules` tracked ندارد؛ lockfileها، README و قرارداد انتشار موجودند؛ CI روی SHA مشخص موفق است. |
| ۲. قابلیت‌های محصول | جزئی بسته | State پایدار رابط فارسی، قراردادهای Registry/Preflight و مسیرهای اصلی محصول شواهد قبولی دارند. Observability سراسری هنوز کامل و مستند نشده است. |
| ۳. زیرساخت و استقرار | Compose محلی پذیرفته؛ Production باز | Dockerfile و Compose محلی، TLS داخلی Elasticsearch، healthcheckها، volumeها، restart policy و secretهای محلی کار می‌کنند. تفکیک Development/Production و سیاست Production برای secret/TLS هنوز تعریف نشده‌اند؛ recovery پس از reboot میزبان اثبات نشده است. |
| ۴. پذیرش نسخهٔ نهایی | بیشتر آزمون‌های محلی پذیرفته؛ Release نهایی باز | CI، E2E واقعی و synthetic، restart/recovery سرویس‌ها، حفظ Session و هم‌زمانی در Session واحد Compose موفق‌اند. Release Manifest نسخهٔ نهایی و tag انتشار هنوز ایجاد نشده‌اند. |

## شواهد بسته‌شده

- شاخهٔ پیش‌فرض مخزن `nexusops-development` است و `main` به‌عنوان تاریخچه نگه داشته شده است.
- بررسی tree روی SHA شاخهٔ توسعه: `TRACKED_NODE_MODULES_COUNT=0`.
- Python با lockfile دارای hash و n8n با `package-lock.json` تثبیت شده‌اند؛ README، ساختار مخزن و `docs/release-contract.fa.md` موجودند.
- GitHub Actions run `47357194436` روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` با نتیجهٔ موفق پایان یافت؛ job کامپایل و تست‌ها موفق بودند.
- State رابط فارسی بین چند process و پس از restart با commit `a535a583d1a067f977b3a522f915e00702474833` پذیرفته شده است.
- Compose محلی شامل Dockerfile، Elasticsearch، MCP، n8n، UI، TLS داخلی، healthcheck، restart policy و volumeهای پایدار است. Ollama روی میزبان ویندوز و GPU باقی می‌ماند.
- دادهٔ فعال Elasticsearch با backup شناسهٔ `nexusops-es-20261204T110048Z-de281def` بازیابی و با SHA-256، mapping، تنظیمات، شمارش و aliasها تطبیق داده شد. نتیجه `overall=PASS` بود.
- شش alias واقعی به‌صورت افزایشی اضافه شدند و aliasهای synthetic تغییر نکردند.
- اجرای پس از restart Compose: `nx-8` شمارش ۱۲۵۶ فارغ‌التحصیل synthetic، `nx-9` سهم ماهانهٔ Python در JobVision برابر ۶٫۱۷٪ و ۶٫۲۳٪، و `nx-10` تحلیل همسویی دروس را با موفقیت برگرداند.
- پس از restart Compose، دو درخواست از یک Session تازهٔ n8n موفق شدند: شمارش فارغ‌التحصیلان و رفع ابهام C002. Session یکسان، traceهای متمایز `nx-11` و `nx-12`، پاسخ‌های بدون اختلاط و یک revision یکسان تأیید شدند. Workflow `tful5Cg4acuqsUTJ`، revision `16094e51-567f-47ea-9d71-987fd541ae68`؛ هم‌پوشانی واقعی executionها ۹۱٬۸۷۸ ms؛ verdict برابر `PASS`. گزارش جزئی در `deploy/docker/acceptance-2026-12-04.fa.md` ثبت شد.
- این به‌روزرسانی اسناد روی شاخهٔ پیش‌فرض `nexusops-development` انجام شد؛ پذیرش Compose در commit `e94f7c3fa3ab2e5f08528441e6804b3deddd3edc` ثبت شده است.

## موارد باز و معیار بستن

### ۱. تثبیت مخزن و نسخه

**وضعیت: بسته.** معیارهای شاخهٔ اصلی توسعه، حذف `node_modules` از tree، lockfileها، مستندات اصلی و CI روی SHA معین با شواهد بالا محقق شدند.

### ۲. تکمیل قابلیت‌های محصول

**باز: Observability سراسری.** trace ID و لاگ‌ها وجود دارند و healthcheck سرویس‌ها در Compose فعال است؛ با این حال معیار و شواهدی برای هم‌بستگی end-to-end شناسهٔ درخواست میان UI/n8n/MCP، ثبت و نگهداری log/metric، سطح‌بندی خطاها و هشدار سلامت ارائه نشده است.

**معیار بستن:** تعیین قرارداد حداقلی observability برای اجراهای موفق و ناموفق، ردیابی شناسهٔ درخواست بین سرویس‌ها، وضعیت health، سطح log و نگهداری آن؛ سپس ارائهٔ شواهد یک اجرای موفق و یک شکست کنترل‌شده از revision واحد.

### ۳. زیرساخت و استقرار

**باز: تفکیک Production و بازیابی میزبان.** Compose موجود استقرار محلیِ یک‌میزبان است. پروفایل/override مستقل Development و Production وجود ندارد. `.env.docker` برای secretهای محلی به کار می‌رود، اما secret manager یا روش رسمی تزریق/چرخش secret در Production، hostname و گواهی بیرونی، و سیاست انتشار عمومی تعریف نشده‌اند. restart سرویس‌ها و آزمون پس از آن موفق بوده؛ راه‌اندازی خودکار پس از reboot میزبان آزموده نشده است.

**معیار بستن:** ابتدا دامنهٔ استقرار انتخاب شود. سپس پیکربندی Dev/Prod، روش secret و TLS متناسب با همان دامنه مستند و پیاده‌سازی شود؛ آزمون boot/recovery میزبان اجرا شود. اگر مقصد فعلاً فقط همین PC است، محدودیت single-host و عدم انتشار عمومی به‌عنوان تصمیم معماری ثبت شود.

### ۴. پذیرش نسخهٔ نهایی

**باز: بستهٔ انتشار قابل بازتولید.** CI روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` موفق است و پذیرش‌های E2E، بازیابی، restart و concurrency در Compose شواهد دارند. اما برای تعیین یک نسخهٔ واحد نهایی باید همهٔ شواهد به همان commit و پیکربندی/نسخهٔ imageها وصل شوند؛ Release Manifest واحد، digest تصویرها و tag انتشار هنوز ثبت نشده‌اند. آزمون recovery پس از reboot میزبان نیز به مرحلهٔ ۳ وابسته است.

**معیار بستن:** پس از تثبیت پیکربندی و کد نهایی، CI و E2E روی همان SHA اجرا شوند؛ Release Manifest شامل SHA کد، CI run، Compose و image versions/digests، شناسه و revision workflow، شناسه و hash بکاپ، hash داده‌های پذیرفته‌شده، نتایج restart/concurrency/recovery و محدودیت‌ها ثبت شود؛ سپس tag نسخه ساخته شود.

## ترتیب کارهای باقی‌مانده

1. تعریف و پذیرش قرارداد Observability و بررسی trace میان سرویس‌ها.
2. ثبت تصمیم دامنهٔ استقرار (PC محلی یا میزبان Production) و سپس تفکیک Dev/Prod، سیاست secret/TLS و recovery متناسب با آن.
3. تثبیت یک SHA کد/پیکربندی نهایی، اجرای CI و E2E روی همان revision، ساخت Release Manifest و tag.

تا بستن این موارد، استقرار محلی Compose پذیرفته شده، اما نسخهٔ Production/Release نهایی پذیرفته‌شده محسوب نمی‌شود.
