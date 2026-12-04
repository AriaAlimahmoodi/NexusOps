# وضعیت شاخه‌ها و مدیریت پیکربندی NexusOps

خط مبنای این بررسی، شاخهٔ پیش‌فرض `nexusops-development` در کامیت `01c3121fcd769e77bbf8c6268ffac63d55145a07` در ۴ دسامبر ۲۰۲۶ است. فهرست شاخه‌ها با refهای GitHub و روابط تاریخچهٔ کامل Git تطبیق داده شد. «کامیت مختص شاخه» شمارش هویت کامیت است و تکرار محتوایی ناشی از rebase یا cherry-pick را تعیین نمی‌کند.

چارچوب بررسی از فصل ۹ کتاب Software Engineering: A Practitioner’s Approach، بخش‌های ۹٫۱ و ۹٫۶–۹٫۷ گرفته شده است. خط مبنا، شناسهٔ هر مورد پیکربندی، کنترل تغییر و گزارش وضعیت ثبت شده‌اند. طبقه‌بندی شاخه و شیوهٔ حفظ آن تصمیم عملیاتی NexusOps است.

| شاخه | کامیت دقیق | عقب از خط مبنا | مختص شاخه | PR مرتبط | نقش و تصمیم |
|---|---|---:|---:|---|---|
| `audit/nexusops-closure-20261203` | `0049e66fc3c94c71f1a088dbff98a74f45b7002b` | 11 | 0 | [#8](https://github.com/AriaAlimahmoodi/NexusOps/pull/8) | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/agentic-workflow-hardening` | `7b89414f9a0ef08765e9afa323c58186bdb7dbe8` | 691 | 145 | [#1](https://github.com/AriaAlimahmoodi/NexusOps/pull/1), [#3](https://github.com/AriaAlimahmoodi/NexusOps/pull/3), [#4](https://github.com/AriaAlimahmoodi/NexusOps/pull/4), [#5](https://github.com/AriaAlimahmoodi/NexusOps/pull/5) | حفظ برای تاریخچهٔ مختص شاخه |
| `feat/d1-education-mapping` | `21f24d5b18ed8030592b6cf064454dd78ea4cf3d` | 61 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase12-source-preparation` | `3ce975c996b9682dbd32e25316a0d1c0b87f51e5` | 148 | 0 | [#7](https://github.com/AriaAlimahmoodi/NexusOps/pull/7) | حفظ برای PR باز |
| `feat/phase13-jobvision-market-data` | `1e016dca301e37652f07994568255965d9556c2e` | 142 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase14-fpga-course-evidence` | `300e8216d19f7e46a431c6abb06962e78ec9de47` | 139 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase15-computational-indicators` | `63811b3da8a596e47b730f259d85cb1d4985245b` | 133 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase16-controlled-publication` | `5696c8b1bed08522e9eb8f1cde1590f9c3feab04` | 131 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase17-persian-ui` | `abcfdaab5c5a6832c7e48f880424a4f4839fffc4` | 126 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase18-live-audit` | `ac50dc704f5d3ca39dad005192716e6dd32117ee` | 122 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase19-shared-publication` | `a17aabf53849bc603e85b6710fe6f83829c2560c` | 110 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase20-n8n-chat` | `fc3c338243ad729ab1b5aa0fcf2a5d16de46a15b` | 99 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase21-data-coverage` | `8b7010ed8d6b46bcca9f812e84657bbd9c8d47d9` | 76 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/phase22-release-acceptance` | `5127ae1e874673eabdfcc0073d7e6702a1ffad2d` | 71 | 0 | — | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `feat/us-api-source-connectors` | `5ff88386d4b29aca818f2df93dea6a026d2a00fd` | 189 | 0 | [#7](https://github.com/AriaAlimahmoodi/NexusOps/pull/7) | حفظ برای PR باز |
| `fix/course-alignment-reader-inventory` | `a52a2e69b693c9f480926ee4de90eaccca781d2b` | 6 | 0 | [#9](https://github.com/AriaAlimahmoodi/NexusOps/pull/9) | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |
| `fix/management-report-language-and-evidence` | `7caaabe21683d2c4b4fc94379cededab255b9716` | 691 | 111 | [#4](https://github.com/AriaAlimahmoodi/NexusOps/pull/4) | حفظ برای تاریخچهٔ مختص شاخه |
| `fix/production-analytics-real-default` | `3ca692951e04cdd1f4f86902728106ca801c6e65` | 71 | 1 | — | حفظ برای تاریخچهٔ مختص شاخه |
| `integration/phase5-hardening-unification` | `03f45c5acb7f38c8acbfd9a1ffba605a14cfc510` | 600 | 1 | [#6](https://github.com/AriaAlimahmoodi/NexusOps/pull/6) | حفظ برای تاریخچهٔ مختص شاخه |
| `main` | `736a9f83ebd83102f9ea43181fdcbb9b1cbfdfc1` | 692 | 1 | [#2](https://github.com/AriaAlimahmoodi/NexusOps/pull/2), [#3](https://github.com/AriaAlimahmoodi/NexusOps/pull/3) | مرجع تاریخی. کامیت ادغام مستقل دارد |
| `nexusops-development` | `01c3121fcd769e77bbf8c6268ffac63d55145a07` | 0 | 0 | [#8](https://github.com/AriaAlimahmoodi/NexusOps/pull/8), [#9](https://github.com/AriaAlimahmoodi/NexusOps/pull/9) | مرجع فعال توسعه و انتشار |
| `refactor/integration-foundation` | `d1a623faf70b9c75f5be9e112227b206aa52f851` | 262 | 0 | [#1](https://github.com/AriaAlimahmoodi/NexusOps/pull/1), [#2](https://github.com/AriaAlimahmoodi/NexusOps/pull/2), [#5](https://github.com/AriaAlimahmoodi/NexusOps/pull/5), [#6](https://github.com/AriaAlimahmoodi/NexusOps/pull/6) | ادغام‌شده و تاریخی. نام شاخه حفظ می‌شود |

## نتیجهٔ تطبیق

- ۲۲ شاخه، ۲۲ SHA متمایز و هیچ برچسب انتشار در snapshot ثبت شد. ۱۶ شاخهٔ فرعی در تاریخچهٔ خط مبنا قابل دسترس‌اند. از این ۱۶ شاخه، دو مرجع مبدأ و مقصد [PR باز شمارهٔ ۷](https://github.com/AriaAlimahmoodi/NexusOps/pull/7) هستند و ۱۴ شاخه در دستهٔ تاریخیِ ادغام‌شده قرار می‌گیرند.
- پنج شاخه، شامل `main`، کامیت مختص تاریخچهٔ خود دارند. ادغام شدن یک PR در شاخه‌ای دیگر به معنی رسیدن تمام کامیت‌ها به خط مبنای فعلی نیست.
- این بازبینی فقط طبقه‌بندی و مستندسازی را اعمال کرد. نام شاخه‌ها، PRها، محتوای فایل‌ها و تاریخچهٔ موجود حفظ شدند.

## رویهٔ تغییر شاخه‌ها

- پیش از هر تغییر در ref، SHA مبدأ و مقصد، PRهای باز و منشأ انتشار ثبت و بازبینی شوند.
- شاخهٔ ادغام‌شده پس از اتمام کار از فهرست مسیرهای فعال در این گزارش خارج می‌شود. برای بازسازی کار، از SHA ثبت‌شده استفاده کنید.
- هر تغییر بعدی در نام یا موجودیت یک شاخه، تصمیم جداگانه است و به تأیید مالک مخزن، بررسی PRها و تهیهٔ مرجع بازیابی نیاز دارد. به‌روزرسانی این گزارش به‌تنهایی مجوز تغییر ref نیست.
- [قرارداد انتشار](release-contract.fa.md) مرجع بررسی CI و شواهد Runtime است.
