# NexusOps

NexusOps سامانهٔ تحلیل ارتباط برنامه‌های دانشگاهی و بازار کار است. رابط فارسی و گردش‌کار n8n به ابزارهای MCP، موتورهای تحلیلی و Elasticsearch متصل‌اند. دامنهٔ استقرار پذیرفته‌شده، دادهٔ واقعی ایران و دادهٔ آزمایشی NexusOps است.

## نسخه و راه‌اندازی

شاخهٔ مرجع توسعه و آماده‌سازی نسخه `nexusops-development` است. نسخهٔ قابل انتشار با کامیت، نتیجهٔ CI و revision منتشرشدهٔ n8n مشخص می‌شود. [قرارداد انتشار](docs/release-contract.fa.md)

- Python 3.12 مبنای CI و نصب قفل‌شده است.
- Node.js 24 مبنای نصب n8n محلی است. `n8n-local/package-lock.json` نسخهٔ n8n 2.45.6 و درخت وابستگی آن را تعیین می‌کند.
- برای آزمون‌ها، محیط مجازی جداگانه بسازید و از ریشهٔ مخزن اجرا کنید:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm ci --prefix n8n-local
```

برای نصب Python بدون ابزار آزمون، `python -m pip install --require-hashes -r requirements.lock.txt` را در محیط همان نسخه اجرا کنید. تنظیمات اتصال را بر اساس `.env.example` در فایل محلی `.env` قرار دهید. آزمون‌های CI از رمز ساختگی استفاده می‌کنند. برای اجرا، تنظیمات واقعی سرویس‌ها لازم است.

## ساختار مخزن

| مسیر | مسئولیت |
|---|---|
| `server.py` | ورودی سرور MCP |
| `tools/` | Registry، موتورهای تحلیل و داده، adapterها و رابط فارسی |
| `tools/agent/` | برنامه‌ریز درخواست، حافظه و کلاینت تعاملی |
| `tools/runtime/` | پیکربندی اتصال و لاگ‌گذاری |
| `scripts/` | راه‌اندازی، ingestion و ابزارهای بررسی |
| `scripts/diagnostics/` | بررسی‌های دستی قدیمی، شامل موارد وابسته به سرویس زنده |
| `workflows/` | تعریف گردش‌کار عملیاتی و آزمون‌های n8n |
| `configs/` | پروفایل‌ها، نگاشت‌ها و تنظیمات نسخه‌پذیر |
| `tests/` | آزمون‌های خودکار Python |
| `docs/` | تصمیم‌های معماری، شرح داده و شواهد پذیرش |
| `docs/reports/jobvision/` | گزارش‌های ثبت‌شدهٔ ممیزی و پروفایل منبع JobVision |
| `n8n-local/` | manifest و lockfile نصب محلی n8n |

[راهنمای مشارکت و قفل وابستگی‌ها](CONTRIBUTING.md) · [شواهد ممیزی و پذیرش](docs/verification/)

بررسی‌های دستی را از ریشه به‌صورت ماژول اجرا کنید، برای مثال `python -m scripts.diagnostics.test_result_formatter_manual`. آزمون‌های CI در `tests/` اجرا می‌شوند.

`server.py` نقطهٔ ورود MCP است. مسیرهای قدیمی import و اجرای کلاینت تعاملی برای سازگاری حفظ شده‌اند. پیاده‌سازی Agent و پیکربندی Runtime در زیرپوشه‌های متناظر `tools/` نگهداری می‌شوند.

[راهنمای اجرای محلی با Docker Compose](deploy/docker/README.fa.md)
