# بررسی آمادگی پیش از توسعهٔ نهایی NexusOps — ۴ دسامبر ۲۰۲۶

دامنهٔ این بررسی، شاخهٔ پیش‌فرض `nexusops-development` و شواهد پذیرش ثبت‌شده تا ۴ دسامبر ۲۰۲۶ است. کاربر مقصد استقرار را همین PC ویندوز، فقط محلی تعیین کرد. بنابراین انتشار عمومی، دسترسی شبکهٔ بیرونی و TLS ورودی اینترنتی خارج از دامنهٔ این پذیرش است.

## جمع‌بندی

| مرحله | وضعیت | نتیجه |
|---|---|---|
| ۱. تثبیت مخزن و نسخه | بسته | شاخهٔ پیش‌فرض `nexusops-development` است؛ tree شاخه `node_modules` tracked ندارد؛ lockfileها، README و قرارداد انتشار موجودند؛ CI روی SHA مشخص موفق است. |
| ۲. قابلیت‌های محصول | جزئی بسته | State پایدار رابط فارسی، قراردادهای Registry/Preflight و مسیرهای اصلی محصول شواهد قبولی دارند. Observability سراسری هنوز کامل و مستند نشده است. |
| ۳. زیرساخت و استقرار محلی | Compose پذیرفته؛ جداسازی محیط و شروع پس از reboot باز | TLS داخلی Elasticsearch، bind loopback، volumeها، healthcheckها، restart policy و secretهای محلی کار می‌کنند. پروفایل Development/Production و بازیابی خودکار پس از راه‌اندازی ویندوز هنوز باید تعیین و آزموده شوند. |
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
- CI روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` موفق است. اسناد پذیرش بعداً روی همین شاخه تغییر کرده‌اند؛ کد runtime پس از آن تغییر نداشته است.

## موارد باز و معیار بستن

### ۱. تثبیت مخزن و نسخه

**وضعیت: بسته.** معیارهای شاخهٔ اصلی توسعه، حذف `node_modules` از tree، lockfileها، مستندات اصلی و CI روی SHA معین با شواهد بالا محقق شدند.

### ۲. تکمیل قابلیت‌های محصول

**باز: Observability سراسری.** MCP از JSON logging، شناسهٔ درخواست و رخدادهای شروع/پایان ابزار همراه مدت اجرا پشتیبانی می‌کند؛ workflow نیز trace ID و مدت اجرا را در پاسخ برمی‌گرداند. با این حال، UI شناسهٔ درخواست را به n8n ارسال نمی‌کند و شواهدی از اتصال پایدار یک شناسه در سراسر UI→n8n→MCP، نگهداری logها پس از restart، یا هشدار سلامت ثبت نشده است.

**معیار بستن:** قرارداد حداقلی observability برای اجرای موفق و ناموفق تعیین شود؛ correlation ID میان UI/n8n/MCP قابل دنبال‌کردن باشد یا مرزهای شناسه‌ها و نگاشت trace به execution صریح ثبت شوند؛ سلامت سرویس‌ها، مدت اجرا و خطاها در logهای قابل جست‌وجو بمانند. سپس یک اجرای موفق و یک شکست کنترل‌شده روی revision واحد ارائه شود.

### ۳. زیرساخت و استقرار محلی

**باز: تفکیک Development/Production محلی و راه‌اندازی پس از reboot.** مقادیر `.env.docker` با passwordهای مستقل و encryption key ثابت محلی از Git بیرون هستند؛ شبکهٔ داخلی Elasticsearch روی TLS تأییدشده است و هیچ endpoint پروژه روی شبکهٔ بیرونی منتشر نشده است. برای دامنهٔ فقط محلی، TLS ورودی اینترنتی یا secret manager ابری لازم نیست. با این حال، Compose هنوز قرارداد جداگانهٔ Development و اجرای محلی پایدار ندارد. restart policy و restart دستی پذیرفته شده‌اند؛ راه‌اندازی Docker Desktop و سرویس‌ها پس از reboot ویندوز هنوز آزموده نشده است.

**معیار بستن:** تعریف روشن شود که «Development» اجرای آزمایشی ایزوله و «Local Production» اجرای داده‌دار روی همین PC است؛ فایل‌های env/Compose و نام پروژه/volumeها طوری تفکیک شوند که اجرای Dev نتواند داده یا credential محیط پایدار را لمس کند. سپس start، stop، reboot ویندوز و بازگشت سلامت سرویس‌ها و Ollama روی همین میزبان ثبت شود. Secretها فقط در فایل محلی خارج از Git بمانند و فایل دارای رمز در گزارش‌ها/بکاپ‌های قابل اشتراک منتشر نشود.

### ۴. پذیرش نسخهٔ نهایی

**باز: Release Manifest و tag.** CI روی commit `cd34c761f514a646ca7e2add71effcf746a84c6b` موفق است و پذیرش‌های E2E، بازیابی، restart و concurrency در Compose شواهد دارند. برای نسخهٔ واحد نهایی باید همهٔ شواهد به یک SHA کد و پیکربندی وصل شوند؛ Release Manifest و tag انتشار هنوز ثبت نشده‌اند. آزمون reboot میزبان نیز به مرحلهٔ ۳ وابسته است.

**معیار بستن:** پس از تثبیت پیکربندی و کد، CI و E2E روی همان SHA اجرا شوند؛ Release Manifest شامل SHA کد/پیکربندی، CI run، Compose و image versions/digests، شناسه و revision workflow، شناسه و hash بکاپ، hash داده‌های پذیرفته‌شده، نتایج restart/concurrency/reboot و محدودیت‌های «local-only» ثبت شود؛ سپس tag نسخه ساخته شود.

## ترتیب کارهای باقی‌مانده

1. تعریف و پذیرش قرارداد Observability و بررسی correlation/trace میان سرویس‌ها.
2. تفکیک اجرای Development ایزوله از Local Production و آزمون راه‌اندازی پس از reboot ویندوز؛ حفظ دامنهٔ loopback-only و TLS داخلی.
3. تثبیت SHA کد/پیکربندی، اجرای CI و E2E روی همان revision، ساخت Release Manifest و tag.

تا بستن این موارد، استقرار محلی Compose پذیرفته شده، اما نسخهٔ محلی پایدار پس از reboot و بستهٔ Release نهایی هنوز پذیرفته نشده است.
