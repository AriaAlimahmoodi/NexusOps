# مشارکت در NexusOps

مبنای تغییرات `nexusops-development` است. `main` مرجع تاریخی است. برای توسعه از کامیت صریح شاخهٔ مرجع استفاده کنید و دامنهٔ تغییر را در توضیح کامیت یا PR مشخص کنید.

## وابستگی‌ها

- `requirements.txt` ورودی اعلام وابستگی‌های اجرایی Python است. `requirements-dev.in` ورودی توسعه و آزمون است.
- `requirements.lock.txt` و `requirements-dev.lock.txt` نسخه‌ها و هش فایل‌های نصب را ثبت می‌کنند. `requirements-dev.txt` ورودی نصب تثبیت‌شدهٔ CI است.
- پس از تغییر اعلام وابستگی Python، هر دو lockfile را از ریشهٔ مخزن بازتولید و بررسی کنید. نسخهٔ مولد این خط مبنا `uv 0.13.9` است:

```powershell
uv pip compile requirements.txt --python-version 3.12 --universal --generate-hashes --no-annotate --no-header -o requirements.lock.txt
uv pip compile requirements-dev.in --python-version 3.12 --universal --generate-hashes --no-annotate --no-header -c requirements.lock.txt -o requirements-dev.lock.txt
```

- برای نصب JavaScript از `npm ci --prefix n8n-local` استفاده کنید. در تغییر عمدی یک نسخه، manifest و lockfile را کنار هم ثبت کنید. خروجی نصب `node_modules/` را وارد Git نکنید.
- `.env`، دادهٔ خام محلی، وضعیت n8n و فایل SQLite محیط اجرا باید خارج از تغییرات Git بمانند.

## بررسی تغییر

از ریشهٔ مخزن در محیط Python 3.12 اجرا کنید. مقادیر زیر فقط برای شبیه‌سازی تنظیمات CI و آزمون‌های مخزن هستند.

```powershell
$env:ELASTICSEARCH_PASSWORD = 'ci-placeholder'
$env:ELASTICSEARCH_URL = 'http://127.0.0.1:9200'
python -m pytest -q tests
```

پیاده‌سازی‌های مرتبط با انتشار، داده یا workflow باید روی همان commit یا revision یک شاهد قابل ردیابی داشته باشند. [قرارداد انتشار](docs/release-contract.fa.md)
