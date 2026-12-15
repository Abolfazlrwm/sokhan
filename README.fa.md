# سخن · Sokhan

**فارسی** · [English](README.md)

**گفتار فارسی را روی دستگاه خودت به متن تبدیل کن.** یک پیام صوتی را در مرورگر امتحان کن، بدون اینکه ضبط به سرور فرستاده شود. اگر آرشیو قابل جست‌وجو، زیرنویس و API می‌خواهی، سخن را روی سرور خودت اجرا کن.

**[امتحان در مرورگر](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)** · [نصب روی سرور](#install) · [نتایج و محدودیت‌های دقت](benchmarks/README.md) · [مرجع API](https://abolfazlrwm.github.io/sokhan/api.html)

[![CI](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/sokhan?display_name=tag)](https://github.com/Abolfazlrwm/sokhan/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-2dd4bf)](LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/Abolfazlrwm/sokhan/badge)](https://securityscorecards.dev/viewer/?uri=github.com/Abolfazlrwm/sokhan)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%E2%80%933.12-3776ab)](backend/pyproject.toml)
[![Server WER 22.0% on 14 held-out Persian clips](https://img.shields.io/badge/server%20WER-22.0%25%20on%2014%20held--out%20clips-0f766e)](benchmarks/README.md#persian-fine-tunes-on-held-out-clips-measured-2026-12-09)

**نتیجهٔ دموی عمومی در مرورگر:** روی ۳۷ کلیپ کوتاه فارسی، مدل پیش‌فرض فارسی در ۲۶۵ واژهٔ مرجع ۵۲ خطا داشت (**۱۹٫۶٪ خطای واژه‌ای**). مدل چندزبانهٔ `small` روی همان دستگاه ۱۹۷ خطا داشت (**۷۴٫۳٪**). دادهٔ آموزشی مدل فارسی منتشر نشده است؛ روی ۱۴ کلیپی که جمله‌شان در هیچ‌یک از بخش‌های آموزشی عمومی Common Voice که بررسی کردیم نیست، خطایش ۲۷٫۷٪ در برابر ۸۱٫۲٪ است. موتور **سرور** جداگانه سنجیده می‌شود: موتور فارسی پیش‌فرض آن روی همین ۱۴ کلیپ کنارگذاشته **۲۲٫۰٪** خطا دارد، در برابر ۳۷٫۰٪ برای `large-v3-turbo` چندزبانه که جایش را گرفت. [صدا را کنار مرجع و خروجی هر دو مدل مقایسه کن](https://abolfazlrwm.github.io/sokhan/listen/) یا [دادهٔ خام را ببین](benchmarks/results/browser-live-37.json).

**چرا دو نرخ خطا متفاوت‌اند؟** عدد مرورگر روی ۳۷ کلیپ کوتاه و عدد سرور روی
[۱۴ کلیپ کنارگذاشته‌شده](benchmarks/README.md) با ۱۰۰ واژهٔ مرجع اندازه‌گیری شده است.
بازهٔ اطمینان ۹۵ درصدی خطای واژهٔ سرور ۱۳٫۲ تا ۳۱٫۵ درصد است.
با این دو مجموعهٔ متفاوت نمی‌شود گفت کدام نسخه دقیق‌تر است؛ هیچ‌کدام نمایندهٔ ضبط طولانی یا محیط شلوغ نیستند.
[مجوز استفادهٔ غیرتجاری](LICENSE)

### صدا را بشنو، متن را مقایسه کن

در [دموی مرورگر](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo) یکی از سه نمونه را انتخاب کن تا متن مرجع انسانی و **خروجی ثبت‌شدهٔ دو مدل** را از [آزمون ۳۷ کلیپ](benchmarks/results/browser-live-37.json) کنار هم ببینی. این مقایسه به دانلود مدل نیازی ندارد. برای دیدن نتیجهٔ تازه روی دستگاه خودت، «اجرای نمونهٔ انتخابی» را بزن.

[این کلیپ ۳٫۵ ثانیه‌ای Common Voice را بشنو](https://raw.githubusercontent.com/Abolfazlrwm/sokhan/v1.8.0/benchmarks/data/clips/cv_fa_00001501_39aee6016733.wav) یا نمونهٔ اول را در دمو اجرا کن.

| | متن فارسی |
| --- | --- |
| متن مرجع انسانی | معلومه حسابی قاطی کردی |
| خروجی مرورگر، نسخهٔ ۱٫۸ روی CPU | معلومه حسابی قاطی کردی. |

این **یک نمونه** است، نه امتیاز کلی دقت. روی ۱۶ کلیپ کوتاه دیگری که پیش از مقایسهٔ دو روش انتخاب شدند، خروجی ۱۱ کلیپ بهتر شد، ۴ کلیپ تغییری نکرد و ۱ کلیپ بدتر شد. [متن مرجع، خروجی و تعداد خطای هر کلیپ را ببین](benchmarks/results/persian-short-message-ab.json). این آزمون، دقت مصاحبه‌های بلند، لهجه‌های محلی یا جلسات پرنویز را تعیین نمی‌کند.

## کدام روش مناسب است؟

| | دموی مرورگر | نصب روی سرور خودت |
| --- | --- | --- |
| صدا کجا می‌رود؟ | در مرورگر می‌ماند؛ بار اول مدل دانلود می‌شود. | به سرور API که خودت اداره می‌کنی فرستاده می‌شود. |
| به چه درد می‌خورد؟ | پیام صوتی کوتاه، ضبط با میکروفن، دریافت متن یا زیرنویس SRT و WebVTT | پردازش فایل‌های طولانی، آرشیو قابل جست‌وجو، خلاصه‌سازی اختیاری، اتصال به تلگرام یا MCP |
| از کجا شروع کنم؟ | [دمو را باز کن](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)؛ حساب لازم نیست. | [راهنمای نصب با Docker](#install) |

دمو روی CPU به‌طور پیش‌فرض از [مدل Whisper ریزتنظیم‌شده برای فارسی](space/README.md) استفاده می‌کند. در پیام‌های حداکثر ۱۰ ثانیه اولویت با **درستی کلمات** است و زیرنویس ممکن است یک بازه برای کل کلیپ داشته باشد. اگر زمان عبارت‌ها را می‌خواهی، **پیش از اجرا** «خط‌به‌خط با زمان» را فعال کن. نسخهٔ سرور از faster-whisper استفاده می‌کند و [بنچمارک جداگانه دارد](benchmarks/README.md)؛ عددهای آن را به دمو تعمیم نده.

## در نسخهٔ سرور چه امکاناتی هست؟

**برای درست‌کردن یک کلمه لازم نیست دوباره صدا را بارگذاری کنی.** پردازش تمام‌شده را باز کن، کنار بخش زمان‌دار «ویرایش» را بزن و اصلاح را ذخیره کن. کپی متن، جست‌وجو و فایل‌های دانلودی از متن جدید استفاده می‌کنند. با «بازگرداندن متن مدل» می‌توانی همان بخش را به نسخهٔ اولیه برگردانی. این قابلیت برای اصلاح است، نه حذف اطلاعات حساس؛ متن اولیه برای بازگردانی نگه داشته می‌شود.

- صدا یا ویدیو را بارگذاری کن، پیشرفت کار را ببین و خروجی TXT، SRT، VTT، DOCX یا JSON بگیر. هر خط از روی احتمال واژه‌هایش امتیاز می‌گیرد و خط‌هایی که مدل درباره‌شان مطمئن نیست برای بازبینی مشخص می‌شوند. تا وقتی صدا نگهداری می‌شود، پردازش ناموفق را می‌توان دوباره اجرا کرد.
- در آرشیو فارسی با شکل‌های مختلف نوشتن و صفحه‌کلید جست‌وجو کن. **خلاصه‌سازی اختیاری است و پیش‌فرض خاموش است**؛ فعال‌کردن آن به تنظیم سرویس مدل زبانی نیاز دارد.
- برای اتصال به نرم‌افزارهای دیگر، API رونویسی سازگار با OpenAI، وب‌هوک امضاشده، [ربات تلگرام](bot/) و [سرور MCP](mcp-server/README.md) در دسترس‌اند.
- با تنظیم یک سرور SMTP، «فراموشی رمز عبور» با پیوند یک‌بارمصرف، تأیید نشانی ایمیل و هشدار تغییر رمز فعال می‌شود ([راهنمای استقرار](docs/deployment.md#7-email-password-reset-and-verification)).

![بارگذاری، رونویسی و جست‌وجوی آرشیو در داشبورد](docs/assets/demo.gif)

<a name="install"></a>

## شروع سریع (سلف‌هاست)

پیش‌نیاز: داکر با پلاگین compose. Whisper به‌صورت پیش‌فرض روی CPU اجرا
می‌شود — GPU لازم نیست.

```bash
git clone https://github.com/Abolfazlrwm/sokhan.git
cd sokhan
cp .env.example deploy/.env   # compose فایل .env کنار فایل compose را می‌خواند
# در deploy/.env مقدار POSTGRES_PASSWORD را یک رمز طولانی و تصادفی بگذارید
docker compose -f deploy/docker-compose.yml up -d --build
```

- داشبورد وب: http://localhost:3000
- API و مستندات: http://localhost:8000/docs

ورکر مدل Whisper تنظیم‌شده را در اولین رونویسی دانلود می‌کند
(`WHISPER_MODEL_SIZE`؛ پیش‌فرض: نسخهٔ ریزتنظیم‌شدهٔ فارسیِ `large-v3-turbo`، حدود ۸۲۰ مگابایت
و قفل‌شده روی یک commit مشخص؛ [اعتبار مدل‌ها](#اعتبار-مدلها) را ببینید) و آن را روی ولوم `sokhan-data`
(`HF_HOME=/data/huggingface`) نگه می‌دارد، پس ساخت دوبارهٔ کانتینرها مدل را
دوباره دانلود نمی‌کند. برای فعال‌کردن خلاصه‌سازی،
`SUMMARY_ENABLED=true` و متغیرهای LLM خود را در فایل `.env` کنار
`docker-compose.yml` بگذارید.

**ارتقای اسکیما خودکار است.** API موقع استارت دیتابیس را به آخرین نسخهٔ
Alembic می‌رساند (`AUTO_MIGRATE=true`، پیش‌فرض). دیتابیس‌هایی که نسخه‌های تا
۱٫۵ ساخته‌اند (جدول‌ها بدون مهر نسخه ساخته می‌شدند) شناسایی می‌شوند، روی
نسخه‌ای که با آن منطبق‌اند مهر می‌خورند و سپس ارتقا می‌یابند؛ هیچ ردیف
موجودی بازنویسی نمی‌شود. اگر می‌خواهید مهاجرت را مرحلهٔ جداگانهٔ استقرار
کنید، `AUTO_MIGRATE=false` بگذارید (در این حالت API روی اسکیمای قدیمی بالا
نمی‌آید) و اجرا کنید:

```bash
docker compose -f deploy/docker-compose.yml run --rm api \
  alembic -c /app/alembic.ini upgrade head
```

پیش از ارتقا بین نسخه‌ها از ولوم `postgres-data` نسخهٔ پشتیبان بگیرید.

راه‌اندازی جدی — TLS، پروب آمادگی و متریک‌های Prometheus، افزایش ورکرها،
پشتیبان‌گیری، سیاست نگهداری صدا و ابزار خط فرمان `sokhan` — در
[docs/deployment.md](docs/deployment.md) آمده و نشانه‌ها و راه‌حل مشکلات در
[docs/troubleshooting.md](docs/troubleshooting.md). برای مشارکت‌کنندگان،
`make help` همهٔ هدف‌های lint/نوع/تست/E2E را که CI اجرا می‌کند نشان می‌دهد.

### ایمیج‌های از پیش ساخته‌شده (بدون build)

هر پوش به `main` و هر تگ نسخه، ایمیج‌ها را با ورک‌فلو `docker.yml` روی
GHCR منتشر می‌کند تا سلف‌هاست مجبور به کامپایل چیزی نباشد:

```bash
docker pull ghcr.io/abolfazlrwm/sokhan-api:latest
docker pull ghcr.io/abolfazlrwm/sokhan-web:latest
```

`deploy/docker-compose.yml` همین نام‌های ایمیج را کنار بلوک‌های `build:`
خودش نوشته: با `up -d --build` لوکال بسازید، یا با
`docker compose -f deploy/docker-compose.yml pull` و `up -d --no-build`
ایمیج‌های منتشرشده را اجرا کنید. نسخه‌های پین‌شده تابع تگ‌های گیت هستند
(مثل `ghcr.io/abolfazlrwm/sokhan-api:1.16.0`). داشبورد API را از
مسیر `/api` روی همان origin خودش صدا می‌زند و وب‌سرور آن را به
`API_PROXY_TARGET` (پیش‌فرض `http://api:8000`، موقع build) پراکسی می‌کند؛
برای همین یک ایمیج روی هر هاست یا دامنه‌ای کار می‌کند.

## چطور کار می‌کند؟

```mermaid
flowchart LR
    subgraph clients [Clients]
        web["Next.js dashboard<br/>fa/en, RTL-first"]
        bot["Telegram bot"]
        mcp["MCP server<br/>(AI agents)"]
        oai["OpenAI-compatible<br/>clients"]
    end
    web -- "httpOnly cookie + CSRF" --> api
    bot -- "bearer token" --> api
    mcp -- "bearer token" --> api
    oai -- "POST /v1/audio/transcriptions" --> api
    api["FastAPI<br/>auth · jobs · review · exports · quota · search"]
    api -- "SQLAlchemy + Alembic" --> db[("PostgreSQL<br/>users · jobs · segments · usage")]
    api -- "job id" --> redis[("Redis broker")]
    api -- "streamed upload" --> files[("DATA_DIR/audio")]
    redis --> worker["Celery worker<br/>decode → ≤30 s windows cut at pauses<br/>→ faster-whisper → merge → punctuation + polish"]
    worker -- "claim · heartbeat · results" --> db
    files --> worker
    worker -- "HMAC-signed webhook" --> hook["callback_url"]
    worker -. "optional summary" .-> llm["OpenAI-compatible LLM"]
```

- **کارهای صف‌دار و مقاوم در برابر خرابی.** منبع حقیقت، ردیف پایگاه داده است: ورکر هر کار را با یک به‌روزرسانی شرطی (compare-and-set) برمی‌دارد و ضربان (heartbeat) می‌فرستد؛ پس تحویل تکراری هیچ‌وقت یک کار را هم‌زمان دو بار اجرا نمی‌کند و وقتی ضربان ورکرِ ازکارافتاده قطع شود، ورکر دیگری کارش را برمی‌دارد.
- **سهمیهٔ منصفانه.** سقف هر فایل و سهمیهٔ ماهانه، کارهای در صف را رزروشده حساب می‌کنند و طول واقعی صدا پس از رمزگشایی دوباره سنجیده می‌شود، نه فقط متادیتای فایل.
- **سنجیده، نه فرضی.** ادعاهای دقت از بنچمارک نسخه‌دار فارسی با بازهٔ اطمینان بوت‌استرپ می‌آیند و هر بهبود کارایی همراه بنچمارک قابل‌تکرار منتشر می‌شود ([بنچمارک‌ها](benchmarks/README.md)).

جزئیات، از جمله چرخهٔ عمر هر کار و مسیرهای خطا: [docs/architecture.md](docs/architecture.md).

## راهنماها و اتصال‌ها

| می‌خواهم… | از اینجا شروع کنم |
| --- | --- |
| مدل، فضای ذخیره، سهمیه یا خلاصه‌سازی را تنظیم کنم | [راهنمای متغیرهای محیطی](.env.example) |
| سرور را پشت HTTPS راه بیندازم، پایش کنم یا پشتیبان بگیرم | [استقرار](docs/deployment.md) · [رفع اشکال](docs/troubleshooting.md) |
| از REST API استفاده کنم | [مستندات تعاملی روی سرور محلی](http://localhost:8000/docs)؛ `POST /jobs` برای پردازش در صف و `POST /v1/audio/transcriptions` برای درخواست سازگار با OpenAI |
| دستیار هوش مصنوعی یا تلگرام را وصل کنم | [نصب و ابزارهای MCP](mcp-server/README.md) · [ربات تلگرام](bot/) |
| مدل‌ها را مقایسه یا آموزش بدهم | [بنچمارک و عدم‌قطعیت](benchmarks/README.md) · [ریزتنظیم مدل](training/README.md) · [مقایسه با Gradio روی سرور خودم](space/gradio/) |
| در پروژه مشارکت کنم یا مشکلی را گزارش بدهم | [معماری](docs/architecture.md) · [راهنمای مشارکت](CONTRIBUTING.fa.md) · [گزارش امنیتی](SECURITY.md) |
| ببینم چه چیزی منتشر شده و گام بعدی چیست | [تغییرات](CHANGELOG.md) · [نسخه‌ها](https://github.com/Abolfazlrwm/sokhan/releases) · [نقشهٔ راه](docs/ROADMAP.md) |

## داده و حریم خصوصی

دموی مرورگر فایل‌های عمومی و وزن مدل را دانلود می‌کند؛ **صدا را آپلود نمی‌کند**. در نسخهٔ سرور، صداها در `DATA_DIR` و متن‌ها و سابقهٔ مصرف در دیتابیس خودت ذخیره می‌شوند. با `AUDIO_RETENTION_DAYS` می‌توان ضبط پردازش‌های تمام‌شده را بعد از مدتی پاک کرد و متن را نگه داشت. کاربر از صفحهٔ حساب می‌تواند خروجی بگیرد یا حسابش را حذف کند. اتصال‌های اختیاری مسیر جدا دارند: مثلاً اگر خلاصه‌سازی را روشن کنی، متن رونویسی به سرویس مدل زبانی که تنظیم کرده‌ای فرستاده می‌شود.

برای سنجش دقت در **کاربرد خودت**، ضبط‌های نماینده را با رضایت گوینده‌ها روی یک نمونهٔ محلی آزمایش کن. هم صداها و هم گزارش خام را خصوصی نگه دار: خروجی بنچمارک شامل متن مرجع و متن تشخیص‌داده‌شده است. آمار کلی را منتشر کن، نه پیام‌های صوتی افراد.

## اعتبار مدل‌ها

- **موتور سرور (پیش‌فرض):** [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
  ساختهٔ givia با مجوز [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/)؛ این پروژه آن را
  به قالب CTranslate2 با وزن‌های int8 تبدیل و با نام
  [`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
  منتشر کرده است (تغییرات: فقط قالب فایل و دقت وزن‌ها؛ شناسنامهٔ تبدیل در `conversion.json`
  و دلیل تصمیم در [ADR 0009](docs/adr/0009-persian-default-engine.md)). این مدل برای فارسیِ ایران
  تنظیم شده است؛ برای استقرارهایی که بیشتر انگلیسی دارند `WHISPER_MODEL_SIZE=large-v3-turbo` را بگذارید.
- **مدل فارسی دموی مرورگر:** [`C1Tech/whisper_base_persian`](https://huggingface.co/C1Tech/whisper_base_persian)
  (Apache-2.0) از طریق [خروجی ONNX ساختهٔ armantee](https://huggingface.co/armantee/whisper-base-persian-onnx).
- **صدای بنچمارک:** Mozilla Common Voice فارسی، CC-0 ([بنچمارک](benchmarks/README.md#data-attribution)).

## لایسنس

سخن با لایسنس [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)
منتشر می‌شود (متن کامل در [LICENSE](LICENSE)): خواندن، بررسی و ارزیابیِ کد
آزاد است و **استفادهٔ غیرتجاری** (پروژهٔ شخصی، مطالعه، پژوهش، سازمان‌های
غیرانتفاعی) رایگان. **هر استفادهٔ تجاری** — اجرا برای کسب‌وکار، پروژهٔ
مشتری، فروش، یا ارائه به‌عنوان سرویس — به لایسنس تجاریِ پولی از نویسنده
نیاز دارد: [ابوالفضل رنجبران](https://github.com/Abolfazlrwm).

نسخه‌های تا و شامل v1.4.1 (۲۰۲۶-۱۱-۲۶) تحت لایسنس MIT منتشر شده بودند و
تحت همان لایسنس باقی می‌مانند.
