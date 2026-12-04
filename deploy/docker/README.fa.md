# اجرای یکپارچهٔ محلی NexusOps

این پروفایل Compose روی Docker Desktop ویندوز، Elasticsearch، MCP، n8n و رابط فارسی را راه می‌اندازد. Ollama و اجرای مدل روی میزبان ویندوز باقی می‌مانند. نسخهٔ پذیرفته‌شدهٔ میزبان در زمان طراحی از `qwen3:4b` استفاده می‌کند.

## راه‌اندازی اول

فرمان‌ها از ریشهٔ مخزن اجرا می‌شوند. مقادیر `.env.docker.example` را در یک فایل محلی `.env.docker` با رمزهای مستقل و کلید ثابت n8n تکمیل کنید. این فایل در Git ثبت نمی‌شود. سپس:

```powershell
python deploy/docker/prepare_n8n_import.py
docker compose --env-file .env.docker config --quiet
docker compose --env-file .env.docker up -d --build --wait --wait-timeout 240
docker compose --env-file .env.docker ps -a
```

رابط از `http://127.0.0.1:18018` و n8n از `http://localhost:15678` در دسترس‌اند. پورت‌های داخلی MCP و Elasticsearch منتشر نمی‌شوند. پورت‌های پیش‌فرض این محیط با نصب ویندوز فعلی متفاوت‌اند. فضای دادهٔ Elasticsearch، وضعیت n8n و SQLite رابط در volumeهای جدا نگه داشته می‌شوند. برای نگه داشتن آن‌ها هنگام توقف، از `docker compose --env-file .env.docker stop` استفاده کنید.

## اجرای Development ایزوله

محیط Development باید project، volumeها، پورت‌ها و image برنامهٔ جدا از اجرای پایدار داشته باشد. فایل `.env.docker.dev` باید secretهای مستقل داشته باشد؛ آن را از `.env.docker` کپی نکنید. نمونهٔ env در ریشهٔ مخزن است و فایل واقعی در Git نادیده گرفته می‌شود.

برای ساخت فایل secret محلی و اعتبارسنجی پیکربندی، از دستورالعمل جداگانهٔ پذیرش Windows استفاده کنید. اجرای Compose محیط توسعه با project name صریح و فایل overlay انجام می‌شود:

```powershell
docker compose --env-file .env.docker.dev -f compose.yaml -f compose.dev.yaml -p nexusops-dev config --quiet
docker compose --env-file .env.docker.dev -f compose.yaml -f compose.dev.yaml -p nexusops-dev up -d --build --wait --wait-timeout 240
docker compose --env-file .env.docker.dev -f compose.yaml -f compose.dev.yaml -p nexusops-dev ps -a
```

این project نام image برنامه را به `nexusops-dev-app`، پورت‌های UI/n8n را به 28018/25678 و نام volumeها را به پیشوند `nexusops-dev` جدا می‌کند. سرویس Elasticsearch Development تازه و مستقل است و دادهٔ Local Production را وارد نمی‌کند. برای توقف Development بدون حذف داده‌ها:

```powershell
docker compose --env-file .env.docker.dev -f compose.yaml -f compose.dev.yaml -p nexusops-dev stop
```

برای Local Production، فرمان‌های بخش‌های بالا را با `.env.docker` و project name `nexusops-local` اجرا کنید. هیچ‌گاه برای پاک‌سازی محیط از `down -v` استفاده نکنید؛ این گزینه volumeهای داده را حذف می‌کند.

## اتصال Ollama

دسترسی مدل را از کانتینر n8n بررسی کنید:

```powershell
docker compose --env-file .env.docker exec -T n8n node -e "fetch('http://host.docker.internal:11434/api/tags').then(async r=>{if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();if(!d.models.some(m=>m.name==='qwen3:4b'))throw Error('qwen3:4b missing');console.log('OLLAMA_MODEL_READY')}).catch(e=>{console.error(e.message,e.cause?.code||'');process.exit(1)})"
```

اگر این فرمان در حالی شکست خورد که API Ollama از خود ویندوز پاسخ می‌دهد، دسترسی Docker Desktop به listener میزبان باید جداگانه تنظیم شود. endpoint مدل برای فعال کردن workflow لازم است.

## انتشار workflow

پس از راه‌اندازی حساب مالک در رابط محلی n8n، فایل‌های تولیدشده را در همین نمونه import و منتشر کنید:

```powershell
docker compose --env-file .env.docker exec -T n8n n8n import:credentials --input=/imports/credentials.json
docker compose --env-file .env.docker exec -T n8n n8n import:workflow --input=/imports/workflow.json
docker compose --env-file .env.docker exec -T n8n n8n publish:workflow --id=tful5Cg4acuqsUTJ
```

نسخهٔ تولیدشده نام سرویس Compose را برای اتصال MCP و آدرس میزبان را برای Ollama به‌کار می‌برد. نسخهٔ مرجع workflow در Git حفظ می‌شود. فرمان‌های import برای محیط تازهٔ Compose هستند؛ اجرای دوباره روی نمونهٔ پرشده می‌تواند گردش‌کار یا credential هم‌نام را جایگزین کند.

## داده و معیار پذیرش

Elasticsearch کانتینری ابتدا مجزا و خالی است. bootstrap گواهی TLS، حساب خواندنی MCP و حساب محدود UI را فراهم می‌کند، و دادهٔ موجود روی ویندوز را وارد نمی‌کند. برای پذیرش داده و چت، مراحل انتشار یا بازیابی دادهٔ تأییدشده باید روی همین cluster انجام شوند. پذیرش کامل شامل سه شاهد است: پاسخ صحیح با trace تازه روی گردش‌کار منتشرشده، حفظ وضعیت پس از restart و تطبیق شمارش داده با manifest. نتیجهٔ healthcheck صرفاً آماده بودن فرایندهای این مرحله را نشان می‌دهد.
