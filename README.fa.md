# سخن · Sokhan

**فارسی** | [English](README.md)

<div align="center">
  <img src="docs/assets/banner.svg" alt="سخن — گفتار به متنِ فارسی" width="100%">
</div>

[![CI](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Abolfazlrwm/sokhan/actions/workflows/codeql.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/codeql.yml)
[![Docker](https://github.com/Abolfazlrwm/sokhan/actions/workflows/docker.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/docker.yml)
[![Benchmark gate](https://github.com/Abolfazlrwm/sokhan/actions/workflows/benchmark.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/benchmark.yml)
[![Sync demo Space](https://github.com/Abolfazlrwm/sokhan/actions/workflows/sync-space.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/sync-space.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/sokhan?display_name=tag)](https://github.com/Abolfazlrwm/sokhan/releases)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/badge/github_Abolfazlrwm/sokhan)](https://api.securityscorecards.dev/projects/github.com/Abolfazlrwm/sokhan)
[![Landing page](https://img.shields.io/badge/landing_page-abolfazlrwm.github.io%2Fsokhan-2dd4bf)](https://abolfazlrwm.github.io/sokhan/)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-2dd4bf)](LICENSE)

**کیت گفتار به متنِ فارسی‌محور.** یک پیام صوتی بفرستید — متنِ کامل و خلاصه تحویل بگیرید.

**اول در مرورگر امتحانش کنید:** دموی عمومی در
[hf.co/spaces/Abol0pati/sokhan-fa-demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)
مدل Whisper را کاملاً سمتِ مرورگر اجرا می‌کند (transformers.js، ONNX) —
ضبط با میکروفون یا آپلود فایل؛ مرورگرهای WebGPU خودکار **large-v3-turbo**
(دقیق‌ترین موتور اندازه‌گیری‌شده) را انتخاب می‌کنند و small/base برای اجرای
سبک‌تر قابل انتخاب‌اند — بدون هیچ نصبی و
بدون آپلود شدنِ هیچ صدایی. چک‌پوینتِ **فاین‌تیون‌شده** هم به‌صورت اپ Gradio برای میزبانی روی
سرور خودتان منتشر شده ([space/gradio/](space/gradio/)). طبق سیاست قیمت‌گذاری
Hugging Face در ۲۰۲۶، میزبانی Spaceهای Gradio به اشتراک PRO نیاز دارد؛
بنابراین Space رایگان به‌صورت صفحهٔ استاتیک ارائه می‌شود. یک **لندینگ‌پیج** یک‌صفحه‌ای با عددهای
اندازه‌گیری‌شده هم در
[abolfazlrwm.github.io/sokhan](https://abolfazlrwm.github.io/sokhan/)
(به‌طور خودکار از [`site/`](site/) دیپلوی می‌شود) در دسترس است.

سخن کاملاً روی سخت‌افزار خودتان اجرا می‌شود: یک سرویس FastAPI با موتور
faster-whisper، یک ورکر Celery، یک داشبورد Next.js که فارسی‌محور نوشته
شده (راست‌به‌چپ)، و یک ربات تلگرام اختیاری. بدون حساب ابری، بدون قیمتِ
هر دقیقه. کد منبع برای بررسی در دسترس است: استفادهٔ غیرتجاری رایگان است
و استفادهٔ تجاری به مجوز تجاری نیاز دارد (بخش [لایسنس](#لایسنس)).

![داشبورد وب سخن — صفحهٔ اصلی](docs/assets/web-landing-fa.png)

یک اجرای واقعی سر‌به‌سر — یک کلیپ صوتی فارسی آپلود کنید، پیشرفت زنده را
ببینید، متن را تحویل بگیرید (ضبط‌شده روی خودِ اپ واقعی، بدون ماکاپ):

![دموی سخن — آپلود، رونویسی و جست‌وجوی آرشیو](docs/assets/demo.gif)

همان دموی Space، بعد از رونویسی یک کلیپ واقعی Common Voice (فارسی) در
مرورگر بدون سر (کلیپ ۳.۵ ثانیه‌ای، ۵.۰ ثانیه روی دستگاه):

![دموی مرورگری سخن روی Space رایگان — Whisper روی دستگاهِ بازدیدکننده اجرا می‌شود](docs/assets/demo-space.png)

اگر سخن برایتان مفید بود، زدن ستاره در گیت‌هاب به دیگر فارسی‌زبان‌ها کمک
می‌کند پروژه را پیدا کنند.

## دموها

سه راه زنده برای امتحان کردن، از «بدون نصب» تا «محصول واقعی»:

| دمو | کجا اجرا می‌شود | مناسب برای |
| --- | --- | --- |
| [دموی مرورگری (Space رایگان HF)](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo) | مرورگرِ بازدیدکننده — transformers.js، WebGPU/WASM، هیچ صدایی آپلود نمی‌شود | امتحان ۳۰ ثانیه‌ای: میکروفن یا فایل، سه کلیپ آمادهٔ Common Voice فارسی با متن مرجع انسانی و نمایش خطای واژه‌ای هر اجرا، دانلود TXT/SRT؛ خودکار بهترین موتوری که مرورگر پشتیبانی کند را برمی‌دارد (روی WebGPU همان turbo) |
| [اپ مقایسهٔ فاین‌تیون](space/gradio/) | سرور خودتان — faster-whisper روی CPU با int8 | یک کلیپ، هم‌زمان از مدل فاین‌تیون‌شده و پایه؛ با همان پست‌پروس‌های نسخهٔ محصول (پولیش ارتوگرافی + نشانه‌گذاری) و دانلود SRT |
| کل استک | سرور خودتان — `docker compose -f deploy/docker-compose.yml up` | محصول واقعی: API سازگار با OpenAI، داشبورد، سهمیه‌ها، وب‌هوک، ربات تلگرام |

لندینگ‌پیج یک‌صفحه‌ای با عددهای اندازه‌گیری‌شده:
[abolfazlrwm.github.io/sokhan](https://abolfazlrwm.github.io/sokhan/).

## چرا

اکثر ابزارهای گفتار به متن، فارسی را یک فکرِ بعدی حساب می‌کنند. سخن از
اولین کامیت برای فارسی‌زبان‌ها ساخته شده است:

- رابط کاربری اول فارسی است و انگلیسی لوکال دوم (راست‌به‌چپ به‌صورت پیش‌فرض)
- جست‌وجوی آرشیو شبیه‌نویسی‌های عربی را نرمال می‌کند (ي→ی، ك→ک) تا متنی که
  با هر چیدمان کیبورد تایپ شده پیدا شود
- خلاصه‌سازی LLM با پرامپت فارسی انجام می‌شود
- همه‌چیز با یک دستور `docker compose` سلف‌هاست می‌شود

## برای چه کسانی

- **دانشجوها** — از کلاس ضبط بگیرید، متن تمیز و یک خلاصه تحویل بگیرید
- **روزنامه‌نگارها و پادکسترها** — مصاحبه‌های طولانی به متنِ قابل جست‌وجو
- **همه** — ویسِ طولانی بفرستید، متن و یک خلاصهٔ کوتاه بگیرید

## امکانات

- **موتور رونویسی** — صدا با PyAV بلاک‌به‌بلاک از دیسک خوانده می‌شود (بدون
  ffmpeg بیرونی؛ `STREAMING_DECODE`، به‌صورت پیش‌فرض روشن)، به پنجره‌های
  ۳۰ ثانیه‌ای با هم‌پوشانی ۱ ثانیه شکسته می‌شود، با faster-whisper روی CPU
  (int8) رونویسی و دوباره یکی می‌شود: تکرارهای مرز پنجره‌ها حذف و
  تایم‌استمپ‌ها به طول فایل محدود می‌شوند. حافظهٔ مصرفی با بلند شدن ضبط
  بالا نمی‌رود — اندازه‌گیری‌شده ۸۶.۴ مگابایت در برابر ۳۵۵.۶ مگابایت برای
  یک فایل ۳۰ دقیقه‌ای (۴.۱ برابر کمتر)
- **بازنشانی نشانه‌گذاری فارسی** — یک پس‌پردازش قاعده‌محور و قطعی (v1.4)
  جریان خام کلمه‌های Whisper را به متنِ آمادهٔ انتشار تبدیل می‌کند: علامت
  سؤال فارسی روی جمله‌های پرسشی، نقطه در بقیه، نگاشت علائم لاتین به ،/؛/؟،
  اصلاح فاصله‌ها اطراف هر علامت، اعشار و ساعت دست‌نخورده
  (`PUNCTUATION_ENABLED`، به‌صورت پیش‌فرض روشن)
- **خروجی‌ها** — TXT، SRT، WebVTT (همه با تایم‌کد دقیق)، JSON ساختاریافته
  و DOCX؛ داشبورد هم تایم‌لاین سگمنت‌به‌سگمنت با برچسب گوینده و دکمهٔ کپی
  را نشان می‌دهد
- **پرچم بازبینی با اطمینان مدل** — هر سگمنت اطمینانِ `exp(avg_logprob)`
  خودِ مدل را حمل می‌کند؛ بازه‌های زیر `LOW_CONFIDENCE_THRESHOLD` در
  خروجی‌های SRT/VTT/DOCX با «⚠» و در تایم‌لاین داشبورد با نشانِ «نیاز به
  بازبینی» علامت می‌خورند تا بازبین دقیقاً بداند کجا را دوباره بشنود
- **API سازگار با OpenAI** — `POST /v1/audio/transcriptions` با همان
  قرارداد multipart اوپن‌ای‌آی کار می‌کند (`json`، `text`، `srt`، `vtt`،
  `verbose_json`) تا ابزارهای موجود بدون تغییر کد به سرور خودتان اشاره کنند
- **وب‌هوک امضاشده** — هنگام ساخت کاری `callback_url` بدهید تا ورکر در پایان،
  رویداد موفقیت/شکست را با امضای HMAC به آن POST کند
  (`X-Sokhan-Signature: t=…,v1=…`) تا دریافت‌کننده بتواند مبدأ را تأیید کند؛
  یک بار تلاش مجدد و یک endpoint مرده هرگز وضعیت کار را خراب نمی‌کند
- **خط لولهٔ کاری** — آپلود، پایش پیشرفت، دانلود متن؛ Celery + Redis در
  محیط عملیاتی و تردهای درون‌فرآیندی (`CELERY_ENABLED=false`) وقتی اصلاً
  Redis نمی‌خواهید
- **سرور MCP برای عامل‌های هوش مصنوعی** — پوشهٔ [`mcp-server/`](mcp-server/README.md)
  فرمان `sokhan-mcp` را می‌سازد؛ Claude Desktop، Cursor یا هر کلاینت MCP
  می‌تواند روی نمونهٔ خودتان فایل محلی را رونویسی کند، وضعیت پردازش را
  بپرسد، SRT/VTT بگیرد، آرشیو را جست‌وجو کند و سهمیه را ببیند
- **پردازش مقاوم در برابر خرابی** — اگر ورکر وسط کار از کار بیفتد،
  پردازش دیگر گیر نمی‌کند: کار به‌صورت اتمی برداشته می‌شود، در حین اجرا
  ضربان می‌فرستد و پس از خرابی دوباره برداشته می‌شود؛ پردازش ناموفق را
  می‌توان روی همان صدای ذخیره‌شده دوباره اجرا کرد (`POST /jobs/{id}/retry`
  و دکمهٔ «تلاش دوباره» در داشبورد). `GET /readyz` آمادگی دیتابیس/اسکیما،
  فضای ذخیره و صف را گزارش می‌دهد
- **پلن‌ها و سهمیه** — دو سطح آماده: **رایگان** (فایل حداکثر ۱۰ دقیقه‌ای،
  ۳۰ دقیقه در ماه) و **حرفه‌ای** (فایل تا ۱۸۰ دقیقه، ۱۲۰۰ دقیقه در ماه،
  تا وقتی اشتراک منقضی نشده). هر دو مسیر آپلود (`POST /jobs` و
  `POST /v1/audio/transcriptions`) کارِ بیش‌ازسقف را با HTTP 402 صادقانه
  رد می‌کنند (`quota_exceeded` / `file_too_long`)، مشترکِ منقضی‌شده خودکار
  به سقف‌های رایگان برمی‌گردد و اپراتور با
  `POST /admin/users/{email}/plan` اشتراک زمان‌دار صادر می‌کند (تمدیدها
  روی زمان باقی‌مانده سوار می‌شوند)
- **حسابداری سهمیه** — ردیف‌های مصرف هر کاربر سهمیهٔ ماهانه را می‌سازند؛
  سقف‌ها با متغیرهای محیطی `PLAN_*` قابل تنظیم‌اند
- **جست‌وجوی آرشیو** — جست‌وجوی تمام‌متنِ نرمال‌شدهٔ فارسی روی متن‌ها و
  نام فایل‌ها (pg_trgm روی Postgres، ILIKE در بقیه)
- **داشبورد وب** — لندینگ، ورود/ثبت‌نام + ورود کد اتصال، آپلود با ضبط
  درون‌مرورگری، پیشرفت زنده، آرشیوِ قابل جست‌وجو
- **ربات تلگرام** — پیام صوتی بفرستید، متن را تحویل بگیرید؛ نوار پیشرفت زنده
  (▓▓▓░░ ۳۰٪) روی همان پیام تا لحظهٔ تحویل متن به‌روز می‌شود؛ `/quota`،
  `/upgrade` (کاتالوگ پلن‌ها)، `/track`، دکمهٔ خلاصه و کد اتصالی که حساب
  وب شما را به ربات وصل می‌کند؛ ویس‌های بلندتر از سقفِ پلن قبل از آپلود و
  با توضیح فارسی رد می‌شوند
- **خلاصه‌سازی (اختیاری)** — هر endpoint سازگار با OpenAI پشت
  `SUMMARY_ENABLED`؛ بدون کلید، بقیهٔ چیزها همچنان کار می‌کنند
- **جداسازی گوینده (اختیاری)** — `DIARIZATION_ENGINE=stub|energy|pyannote`:
  یک هیوریستیک انرژی بدون وابستگی برای هاست‌های فقط‌CPU، یا دیاوریزیشن
  عصبی واقعی با pyannote؛ برچسب گوینده به سگمنت‌ها و خروجی SRT می‌رسد
  ([ADR 0004](docs/adr/0004-diarization-engines.md))
- **کیت فاین‌تیون** — خط لولهٔ LoRA برای تطبیق Whisper با گفتار فارسی و
  سرو کردن نتیجه با faster-whisper؛ سر‌به‌سر و بدون GPU تأیید شده
  ([training/](training/README.md))، یک‌کلیکی روی GPU رایگان با
  [docs/free-gpu.md](docs/free-gpu.md)

## تصاویر

ورود، ثبت‌نام و ورود با کد اتصال (فارسی):

![داشبورد وب سخن — صفحهٔ ورود](docs/assets/web-login-fa.png)

همان داشبورد در لوکال انگلیسی:

![داشبورد وب سخن — صفحهٔ اصلی (انگلیسی)](docs/assets/web-landing-en.png)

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
(`WHISPER_MODEL_SIZE`، پیش‌فرض `large-v3-turbo`) و آن را روی ولوم `sokhan-data`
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
(مثل `ghcr.io/abolfazlrwm/sokhan-api:1.2.0`). داشبورد API را از
مسیر `/api` روی همان origin خودش صدا می‌زند و وب‌سرور آن را به
`API_PROXY_TARGET` (پیش‌فرض `http://api:8000`، موقع build) پراکسی می‌کند؛
برای همین یک ایمیج روی هر هاست یا دامنه‌ای کار می‌کند.

## توسعه

```bash
# بک‌اند (Python 3.10+؛ مجموعه تست‌ها GPU نمی‌خواهد)
pip install -e "backend[dev]" -e "bot[dev]"
pytest -m "not gpu_optional"          # تست‌های سریع؛ موتور فیک استفاده می‌شود
ruff check backend bot
mypy --config-file backend/pyproject.toml backend/sokhan

# وب (Node 20+)
cd web && npm install && npm run build

# اعتبارسنجی فایل compose
docker compose -f deploy/docker-compose.yml config -q
```

اجرای رونویسی با مدل واقعی به‌صورت لوکال (شبکه + espeak-ng لازم است):

```bash
SOKHAN_REAL_MODEL_TEST=1 pytest backend/tests/test_real_model.py
```

### پیکربندی

| متغیر | پیش‌فرض | توضیح |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./sokhan-dev.sqlite3` | در محیط عملیاتی Postgres |
| `REDIS_URL` | `redis://localhost:6379/0` | broker/backend سِلِری |
| `CELERY_ENABLED` | `true` | `false` یعنی کارها درون‌فرآیندی (بدون Redis) |
| `DATA_DIR` | `./data` | محل ذخیرهٔ صداهای آپلودشده |
| `WHISPER_MODEL_SIZE` | `large-v3-turbo` | هر اندازهٔ faster-whisper یا شناسهٔ Hub — مثلاً `medium`، `large-v3`، یا `Abol0pati/whisper-small-fa-sokhan` |
| `WHISPER_HOTWORDS` | `` | فهرست واژهٔ داغ برای اسم‌ها/برندها/اصطلاحات |
| `WHISPER_DEVICE` | `cpu` | یا `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8` | روی GPU: `float16` |
| `FREE_MINUTES_PER_USER_PER_MONTH` | `30` | سهمیهٔ ماهانهٔ پلن رایگان هر کاربر |
| `PLAN_FREE_MAX_FILE_MINUTES` | `10` | سقف طول فایل در پلن رایگان |
| `PLAN_PRO_MAX_FILE_MINUTES` | `180` | سقف طول فایل برای مشترکِ فعال حرفه‌ای |
| `PLAN_PRO_MONTHLY_MINUTES` | `1200` | سهمیهٔ ماهانهٔ مشترکِ فعال حرفه‌ای |
| `ADMIN_API_KEY` | خالی | رمز مشترک برای `POST /admin/users/{email}/plan`؛ خالی یعنی سطح ادمین غیرفعال |
| `MAX_UPLOAD_MB` | `200` | سقف حجم آپلود |
| `PUNCTUATION_ENABLED` | `true` | پس‌پردازش قاعده‌محور نشانه‌گذاری فارسی |
| `LOW_CONFIDENCE_THRESHOLD` | `0.5` | اطمینان سگمنت زیرِ این مقدار پرچم بازبینی می‌گیرد |
| `STREAMING_DECODE` | `true` | خواندن بلاک‌به‌بلاک صدا (حافظهٔ اوج ∝ پنجره، نه طول فایل) |
| `WEBHOOK_SIGNING_SECRET` | خالی | رمز HMAC برای کال‌بک‌های پایان کار (`X-Sokhan-Signature`)؛ خالی یعنی بدون امضا |
| `WEBHOOK_ALLOW_PRIVATE_TARGETS` | `false` | اجازهٔ کال‌بک به نشانی‌های خصوصی/لوکال (فقط برای نصب تک‌کاربرهٔ مورد اعتماد) |
| `LOGIN_MAX_FAILURES` / `LOGIN_FAILURE_WINDOW_SECONDS` | `10` / `900` | تعداد ورود ناموفق برای هر نشانی و ایمیل پیش از `429`؛ `0` یعنی غیرفعال |
| `SUMMARY_ENABLED` | `false` | فلگ امکان خلاصه‌سازی با LLM |
| `LLM_API_BASE` / `LLM_API_KEY` / `LLM_MODEL` | خالی | endpoint سازگار با OpenAI |
| `TELEGRAM_BOT_TOKEN` | خالی | فعال‌سازی فرایند ربات |
| `BOT_API_SECRET` | خالی | رمز مشترکی که ربات به `POST /auth/telegram` می‌فرستد؛ روی API و ربات یک مقدار بگذارید، خالی یعنی ورود تلگرامی غیرفعال |
| `WEB_BASE_URL` | `http://localhost:3000` | لینک‌هایی که ربات می‌فرستد |
| `API_BASE_URL` | `http://localhost:8000` | آدرس API که ربات صدا می‌زند |
| `NEXT_PUBLIC_API_BASE` | خالی (همان origin، `/api`) | آدرس API که اپ وب صدا می‌زند، فقط وقتی API روی هاست جدا است (زمان build) |
| `API_PROXY_TARGET` | `http://api:8000` | مقصد پراکسی `/api` در وب‌سرور (زمان build) |

فهرست کامنت‌دار در [.env.example](.env.example).

## سطح API

| Endpoint | کارکرد |
| --- | --- |
| `POST /auth/register`، `POST /auth/login` | حساب‌های ایمیلی |
| `POST /auth/token-login`، `POST /auth/telegram` | کدهای اتصال / پیوند ربات |
| `POST /jobs` | آپلود صدا (`language`، `want_summary`، `callback_url` اختیاری) و ساخت کار در صف |
| `GET /jobs` / `GET /jobs/{id}` | فهرست، و جزئیات با پیشرفت + سگمنت‌ها |
| `GET /jobs/{id}/transcript?format=txt\|srt\|vtt\|json\|docx` | خروجی‌ها |
| `GET /jobs/{id}/summary` | خلاصهٔ LLM وقتی فعال است |
| `GET /search?q=…` | جست‌وجوی آرشیو با نرمال‌سازی فارسی |
| `GET /quota` | پلن، مصرف ماهانه و سقف طول فایل |
| `GET /plans` | کاتالوگ عمومی پلن‌ها (سقف‌های رایگان / حرفه‌ای) |
| `GET /admin/users/{email}` | اپراتور: پلن و تاریخ انقضای یک کاربر |
| `POST /admin/users/{email}/plan` | اپراتور: صدور اشتراک حرفه‌ای برای N روز (تمدیدها تجمیع می‌شوند) یا بازگشت به رایگان؛ هدر `X-Admin-Key` لازم است |
| `POST /v1/audio/transcriptions` | رونویسی سازگار با OpenAI |

## ساختار ریپازیتوری

```
backend/     سرویس FastAPI، موتور Whisper، خط لولهٔ ورکر، Alembic
web/         داشبورد Next.js (fa/en، راست‌به‌چپ‌محور)
bot/         ربات تلگرام با aiogram 3
benchmarks/  بنچمارک WER بازتولیدپذیر روی کلیپ‌های واقعی Common Voice (فارسی)
training/    خط لولهٔ فاین‌تیون Whisper فارسی (LoRA)
deploy/      docker-compose برای سلف‌هاست با یک دستور
docs/        یادداشت‌های معماری و سوابق تصمیم (ADR)
site/        لندینگ‌پیج GitHub Pages (دیپلوی خودکار)
```

## داده و حریم خصوصی

محصولی که با ضبط‌های صوتی سروکار دارد باید سیاستِ داده‌اش را صریح بنویسد،
نه ضمنی بگذارد:

- **سلف‌هاست یعنی دستگاه خودتان.** صدا در `DATA_DIR` همان سروری می‌نشیند که
  خودتان اجرا می‌کنید؛ متن‌ها و ردیف‌های مصرف در Postgres خودتان‌اند و حذف
  یک کار یعنی حذف واقعی فایل آن — هیچ تکراری به سرویس ثالثی نمی‌رود و هیچ
  تلفن‌خانه‌ای در کار نیست. Whisper کلاً لوکال اجرا می‌شود و در مسیر
  رونویسی هیچ API ابری وجود ندارد.
- **دموی مرورگری هیچ‌چیز آپلود نمی‌کند.** Space عمومی با transformers.js
  (ONNX، q8) داخل مرورگرِ بازدیدکننده اجرا می‌شود: هم وزن‌های مدل و هم صدا
  روی دستگاه خودِ او می‌مانند. تنها ترافیک شبکه، دانلود مدلِ عمومی از
  Hugging Face Hub است.
- **بدون تله‌متری.** بک‌اند صفر آنالیتیکس و صفر ردیابی دارد و هیچ تماس
  خروجی‌ای ندارد مگر قابلیت‌های اختیاری که خودتان پیکربندی کنید (مثل
  endpoint خلاصه‌سازی LLM).
- **سیاست نگهداری با اپراتور است.** شما تصمیم می‌گیرید `DATA_DIR` و
  کارهای قدیمی کِی پاک شوند؛ در اسکیمای دیتابیس هیچ کپی دیگری از صدا ذخیره
  نمی‌شود.

## وضعیت پروژه و محدودیت‌های صادقانه

- دقت: اندازه‌گیری‌شده روی نمونهٔ ثابت عمومی — ۱۲ کلیپ واقعی Common Voice
  (فارسی)، ۶۱ ثانیه صدا، مرجعِ تأییدشدهٔ انسانی؛ همهٔ عددهای زیر از
  [benchmarks/](benchmarks/README.md) بازتولیدشدنی‌اند. **پشتهٔ decode v3**
  (فیلتر VAD پیش‌فرض، بدون پرامپت به‌صورت پیش‌فرض، و نگهبانِ رانشِ زبان)
  روی `small` عدد **WER 72.5% / CER 25.7%** می‌دهد و **موتور پیش‌فرض
  `large-v3-turbo` است: WER 40.0% / CER 10.2%** (بازهٔ اطمینان ۹۵٪:
  ۲۹٫۵ تا ۵۴٫۷٪) در برابر ۵۰٫۰٪ / ۱۵٫۸٪ برای پروفایل `medium` در همان کلاس
  حافظه (`WHISPER_MODEL_SIZE=medium` برای حالت متعادل). نرخ‌ها به‌صورت
  پیکره‌ای و جمله‌به‌جمله محاسبه می‌شوند و بازهٔ اطمینان bootstrap دارند؛ روی
  ۱۲ کلیپ، جهش از `small` به `medium`/turbo از نظر آماری قطعی است، ولی
  تفاوت turbo و `medium` (‎−۱۰ واحد، بازهٔ ‎−۲۴٫۷ تا ‎+۳٫۵) هنوز قابل
  تفکیک نیست. دموی مرورگری هم روی مرورگرهای WebGPU همان موتور turbo را
  خودکار انتخاب می‌کند؛ پیش‌فرض دموی CPU یک مدل سبکِ ریزتنظیم‌شده برای فارسی است. فاین‌تیون
  GPU — LoRA روی `whisper-small`، ۵۰۰ کلیپ، T4 رایگان Colab — عدد
  **WER 68.8% / CER 23.6%** می‌گیرد
  ([Abol0pati/whisper-small-fa-sokhan](https://huggingface.co/Abol0pati/whisper-small-fa-sokhan))؛
  یعنی ۳٫۷ واحد بهتر از smallِ ریزتنظیم‌نشده روی تخمین نقطه‌ای، ولی در
  محدودهٔ نویزِ این نمونهٔ کوچک (بازهٔ ‎−۲۰٫۵ تا ‎+۱۱٫۳). برای ماشین‌هایی که
  رمِ `medium`/turbo ندارند انتخاب معقولی است
  (`WHISPER_MODEL_SIZE=Abol0pati/whisper-small-fa-sokhan`؛ faster-whisper
  شناسهٔ Hub را مستقیماً لود می‌کند).
  این عددها همچنان به‌خاطر عامیانه و پرنویز بودن Common Voice فارسی بالاست؛
  گفتار بازخوانی خیلی ساده‌تر است. روش کامل و خروجیِ هر کلیپ:
  [benchmarks/README.md](benchmarks/README.md).
- برچسب گوینده به موتور دیاوریزیشنی که انتخاب می‌کنید وابسته است. `energy`
  یک هیوریستیک است: برچسب‌هایش شباهت صوتی را توصیف می‌کنند نه هویتِ تأییدشده
  را، و بعد از دو گوینده به مشکل می‌خورد. `pyannote` همان چیزِ واقعی است اما
  وزن‌های گیت‌شدهٔ HF به‌علاوهٔ توکن می‌خواهد (ببینید
  [ADR 0004](docs/adr/0004-diarization-engines.md)). با `stub` — پیش‌فرض —
  سگمنت‌ها برچسب گوینده ندارند.
- حافظه با طراحی محدود می‌شود: ورکر صدا را بلاک‌به‌بلاک می‌خواند
  (`STREAMING_DECODE`، پیش‌فرض روشن) به‌جای دیکدکردن کل فایل — یک ضبط
  ۳۰ دقیقه‌ای به اوج ۸۶.۴ مگابایت می‌رسد در برابر ۳۵۵.۶ مگابایت دیکد کامل
  (اندازه‌گیری‌شده روی WAVهای یکسان). موتورهای دیاوریزیشنی که به سیگنال کامل
  نیاز دارند (`energy`، `pyannote`) همچنان مسیر قدیمیِ دیکد کامل را می‌روند.

## نقشه راه

اولویت‌های فعال پروژه در [نقشهٔ راه نسخه‌بندی‌شده](docs/ROADMAP.md)
با معیار پذیرش مشخص نگهداری می‌شوند:

- **گسترش فاین‌تیون فارسی:** اجرای فعلی LoRA با ۵۰۰ کلیپ، زیر پشتهٔ
  decode نسخهٔ ۳ به WER برابر ۶۸٫۸٪ رسیده و ۳٫۷ واحد از مدل `small`
  پایه بهتر است — در محدودهٔ نویزِ نمونهٔ ۱۲ کلیپی. گام بعدی آموزش روی مانیفست کامل ۱۰ ساعته و ارزیابی روی
  مجموعهٔ آزمون بزرگ‌تر و مستقل از گوینده است
  ([training/](training/README.md)).
- **انتشار مدل فاین‌تیون‌شده برای مرورگر:** مسیر خروجی ONNX آماده است؛
  با انتشار مدل در Hugging Face، گزینهٔ آن در انتخاب‌گر مدل دموی مرورگر
  فعال می‌شود ([training/export_web_onnx.py](training/export_web_onnx.py)).
- **گسترش بنچمارک:** نمونهٔ فعلی ۱۲ کلیپ دارد؛ هدف، ساخت مجموعه‌ای بزرگ‌تر
  با متن مرجع بازبینی‌شده توسط انسان است تا اختلاف‌های کوچک WER قابل
  اتکاتر شوند ([issue #29](https://github.com/Abolfazlrwm/sokhan/issues/29)).

قابلیت‌های ارسال‌شده، معیارهای پذیرش و وضعیت دقیق هر کار در
[docs/ROADMAP.md](docs/ROADMAP.md) ثبت می‌شوند.

## لایسنس

سخن با لایسنس [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)
منتشر می‌شود (متن کامل در [LICENSE](LICENSE)): خواندن، بررسی و ارزیابیِ کد
آزاد است و **استفادهٔ غیرتجاری** (پروژهٔ شخصی، مطالعه، پژوهش، سازمان‌های
غیرانتفاعی) رایگان. **هر استفادهٔ تجاری** — اجرا برای کسب‌وکار، پروژهٔ
مشتری، فروش، یا ارائه به‌عنوان سرویس — به لایسنس تجاریِ پولی از نویسنده
نیاز دارد: [ابوالفضل رنجبران](https://github.com/Abolfazlrwm).

نسخه‌های تا و شامل v1.4.1 (۲۰۲۶-۱۱-۲۶) تحت لایسنس MIT منتشر شده بودند و
تحت همان لایسنس باقی می‌مانند.
