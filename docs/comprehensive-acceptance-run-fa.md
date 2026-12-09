# باتری پذیرش جامع NexusOps

این بسته با یک اجرا مسیرهای اصلی را در یک گزارش checkpointدار می‌سنجد: ۶ کنترل فقط‌خواندنی MCP/ELK و ۳۰ ورودی چت، شامل فارسی رسمی و محاوره‌ای، انگلیسی، آمار، تحلیل، جست‌وجوی چندایندکسی، ابهام‌زدایی، مرز دامنه و گفت‌وگوی چندنوبتی.

نسخهٔ فعلی wrapperهای JSON تو‌در‌تو MCP را باز می‌کند، خلاصهٔ جست‌وجو را بدون ذخیرهٔ سندهای برگشتی می‌نویسد، و دسترسی n8n API را پیش از شروع چت بررسی می‌کند. برای بررسی سریع MCP بدون ارسال هیچ پرسش چتی از `--mcp-only` استفاده کنید.

## چه چیزی اندازه‌گیری می‌شود؟

- **خط مبنای زنده:** شمار فارغ‌التحصیلان از MCP خوانده می‌شود؛ عدد ثابتِ قدیمی در آزمون استفاده نمی‌شود.
- **MCP و ELK:** فهرست ابزارها، شمارش، سرچ سراسری با دست‌کم دو ایندکس، تحلیل شکاف، محدودیت روند زمانی و خطای ساختاریافته برای دیتاست نامعتبر.
- **چت و ابزار:** هر درخواست با نشست یکتا یا نشست مشترک گفت‌وگو اجرا می‌شود. در صورت دسترسی API n8n، اجرای دقیق با session ID پیدا شده و ابزار انتخاب‌شده، trace و timings بررسی می‌شوند.
- **تعامل و زبان:** پرسش محاوره‌ای، ابهام شناسهٔ درس، پیگیری به «دومی»، درخواست مبهم، فارسی/انگلیسی و ارقام فارسی.
- **تحلیل:** حد علّیت، عدم استنتاج از نبود مستند، پوشش منابع و جداکردن شواهد از برداشت.

این مجموعه داده‌ای در Elasticsearch ایجاد، ویرایش یا حذف نمی‌کند و درخواست‌های مدل را موازی نمی‌کند. پاسخ‌های تحلیلی و طبیعی بودن محاوره همچنان نیاز به بازبینی انسانی دارند؛ گزارش خودکار این بخش را صریحاً باز می‌گذارد.

## اجرای کامل روی Windows / PowerShell

پیش‌نیازها: Docker Compose و سه سرویس Elasticsearch، MCP و n8n سالم باشند؛ workflow اصلی فعال باشد؛ متغیر `N8N_API_KEY` مجوز خواندن executionها را داشته باشد. URL دقیق Production Chat Trigger را از n8n بگیرید.

```powershell
$ErrorActionPreference = 'Stop'
$python = "$env:LOCALAPPDATA\Programs\Python\Python315\python.exe"
$repo = "$env:USERPROFILE\NexusOps-compose"

# آدرس واقعی Production Chat Trigger را اینجا قرار دهید.
$env:NEXUSOPS_CHAT_URL = 'http://127.0.0.1:15678/webhook/<CHAT-TRIGGER-ID>/chat'
$env:NEXUSOPS_MCP_URL = 'http://127.0.0.1:8000/mcp'
$env:N8N_BASE_URL = 'http://127.0.0.1:15678'
$env:N8N_WORKFLOW_ID = 'tful5Cg4acuqsUTJ'

Set-Location $repo
& $python -m pytest -q tests\test_comprehensive_acceptance_runner.py
if ($LASTEXITCODE -ne 0) { throw 'آزمون‌های خود باتری ناموفق شدند.' }

if (-not $env:N8N_API_KEY) {
    $secure = Read-Host 'کلید API n8n را وارد کنید' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $env:N8N_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

& $python scripts\run_comprehensive_acceptance.py --timeout 240 --execution-wait 45 --report reports\comprehensive-acceptance-latest.json
if ($LASTEXITCODE -ne 0) { throw "باتری پذیرش کامل شد اما وضعیت نهایی PASS نیست؛ گزارش: $repo\reports\comprehensive-acceptance-latest.json" }
```

عبارت `<CHAT-TRIGGER-ID>` را با شناسهٔ واقعی webhook جایگزین کنید. در صورت استفاده از URL کامل Production، همان URL را در `NEXUSOPS_CHAT_URL` بگذارید.

## ادامه پس از قطع اجرا

هر مورد بلافاصله در گزارش ثبت می‌شود. برای ادامه، همان آرگومان‌های endpoint و report را نگه دارید و `--resume` اضافه کنید:

```powershell
& $python scripts\run_comprehensive_acceptance.py --timeout 240 --execution-wait 45 --report reports\comprehensive-acceptance-latest.json --resume
```

مواردی که در checkpoint هر دو بخش پاسخ و مسیر ابزارشان PASS شده‌اند تکرار نمی‌شوند.

## بررسی سریع فقط MCP

این اجرا شش کنترل MCP را انجام می‌دهد و چت/مدل را فراخوانی نمی‌کند:

```powershell
& $python scripts\run_comprehensive_acceptance.py --mcp-only --mcp-url 'http://127.0.0.1:18000/mcp' --report reports\comprehensive-acceptance-mcp-latest.json
```

کنترل سرچ سراسری از `search_all_elasticsearch` استفاده می‌کند و برای PASS شدن نیاز دارد عبارت `Python` و دست‌کم دو منبع در خروجی تأیید شوند و ابزار `query_mode=single_pooled_request` و `elasticsearch_request_count=1` را گزارش کند. ابزار `search_elasticsearch` جست‌وجوی سندمحور و محدود است و برای اثبات این قرارداد استفاده نمی‌شود.

## تفسیر نتیجه

- **PASS:** هر ۶ کنترل MCP، هر ۳۰ پاسخ، و هر ۳۰ مسیر ابزار معتبر بوده‌اند.
- **FAIL:** یک یا چند قرارداد داده/پاسخ/مسیر ابزار نقض شده است؛ جزئیات همان test ID در JSON است.
- **BLOCKED:** MCP baseline یا API metadata در دسترس نبوده؛ پاسخ چت به‌تنهایی به‌عنوان موفقیت کامل اعلام نمی‌شود.
- گزارش برای ارزیابی کیفی مدل فیلد `manual_review` و rubric دارد. قبل از اعلام پذیرش هوشمندی، پاسخ‌های تحلیلی، محاوره‌ای و مکالمه‌ای را با rubric مرور کنید.

## فایل‌های گزارش

`reports/comprehensive-acceptance-latest.json` شامل پرسش، پاسخ کوتاه‌شده، نتیجهٔ کنترل‌ها، session/trace/execution ID، ابزارهای فراخوانی‌شده، timings، خط مبنای زنده، موانع و فهرست بازبینی انسانی است. پاسخ‌های خام اسناد ELK و اسرار در گزارش ذخیره نمی‌شوند.
