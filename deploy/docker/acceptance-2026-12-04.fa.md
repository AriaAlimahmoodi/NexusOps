# NexusOps — پذیرش Compose روی ویندوز، ۴ دسامبر ۲۰۲۶

کامیت اجرا: `9cd9b4351147f14bbf390fb90497f694ea222732`. n8n کانتینری نسخهٔ 2.45.6 و workflow `tful5Cg4acuqsUTJ` را اجرا کرد. Ollama و مدل `qwen3:4b` روی میزبان ویندوز باقی ماندند و دسترسی n8n با `OLLAMA_MODEL_READY` تأیید شد. این پذیرش به revision مستقل نمونهٔ n8n بومی ویندوز ارجاع نمی‌دهد.

- `nx-1` مسیر Production Chat و کنترل دامنهٔ Purdue را تأیید کرد.
- `nx-3` پیش از restart، شمارش ۱۲۵۶ فارغ‌التحصیل آزمایشی را با یک نتیجهٔ موفق و صفر خطا برگرداند.
- پس از توقف و شروع مجدد Compose، هر چهار سرویس اصلی سالم شدند و دو مرحلهٔ راه‌اندازی با کد صفر پایان یافتند.
- `nx-4` پس از restart همان ۱۲۵۶ را برگرداند. UTF-8 پاسخ HTTP با خواندن مستقیم بایت‌ها تأیید شد. `COMPOSE_RESTART_ACCEPTANCE_PASSED` ثبت شد.

| alias | شمارش تأییدشده پس از restart |
|---|---:|
| university_graduates_synthetic | 1256 |
| university_courses_synthetic | 367 |
| course_graduate_records_synthetic | 8256 |
| skill_mapping_synthetic | 633 |
| job_postings_synthetic | 600 |

SHA-256 آرشیو آزمایشی منتشرشده: `82f9db9fea80ceed4ab9b193b9733ae0acc999b638054119d3b738c49bbcc8f2`.

پذیرش مسیر چت آزمایشی، بازیابی دستی تک‌میزبان و ماندگاری داده و گردش‌کار پس از stop/up تکمیل شد. انتقال دادهٔ واقعی ایران از محیط قبلی، شمارش و آزمون زندهٔ آن در این اجرا انجام نشده است. پذیرش انتشار عمومی نیز دامنهٔ جداگانه دارد.
