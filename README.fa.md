# سخن · Sokhan

**فارسی** · [English](README.md)

سخن گفتار فارسی را به متن تبدیل می‌کند. می‌توانی آن را به‌شکل یک برنامهٔ وب با API روی سرور خودت اجرا کنی، یا یک ضبط کوتاه را در مرورگر امتحان کنی؛ آنجا صدا از دستگاهت بیرون نمی‌رود.

**[دموی مرورگر](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)** · [نصب روی سرور](#نصب-روی-سرور) · [دقت](#دقت) · [مرجع API](https://abolfazlrwm.github.io/sokhan/api.html)

[![CI](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/sokhan?display_name=tag)](https://github.com/Abolfazlrwm/sokhan/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-2dd4bf)](LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/Abolfazlrwm/sokhan/badge)](https://securityscorecards.dev/viewer/?uri=github.com/Abolfazlrwm/sokhan)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%E2%80%933.12-3776ab)](backend/pyproject.toml)

## سخن چه می‌کند

- گفتار فارسی را از فایل صوتی و ویدئویی روی CPU به متن تبدیل می‌کند و به GPU نیازی ندارد. موتور پیش‌فرض TinyASR است که بستهٔ فارسیِ int4 آن ۳۴٫۲ مبی‌بایت است و انگلیسی را هم پشتیبانی می‌کند. موتور دیگر، ریزتنظیم فارسیِ Whisper `large-v3-turbo` است (`ENGINE=whisper`).
- داشبورد وب فارسی و انگلیسی: آپلود، دنبال‌کردن پیشرفت، اصلاح یک خط، جست‌وجو در آرشیو و دانلود TXT، SRT، VTT، DOCX یا JSON. با موتور Whisper، خط‌هایی که مدل درباره‌شان مطمئن نبوده برای بازبینی علامت می‌خورند.
- REST API با صف، `POST /v1/audio/transcriptions` سازگار با OpenAI، وب‌هوک امضاشده برای پایان کار، [ربات تلگرام](bot/) و [سرور MCP](mcp-server/README.md).

![آپلود، رونویسی و جست‌وجو در آرشیو داشبورد نسخهٔ سرور](docs/assets/demo.gif)

## امتحان کن

[دموی مرورگری](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo) بستهٔ فارسی TinyASR، یعنی همان موتور پیش‌فرض سرور، را با WebAssembly روی CPU خودت اجرا می‌کند و بار اول حدود ۳۹ مگابایت دانلود دارد: پیام صوتی ضبط کن یا یک نمونه را انتخاب کن، بعد متن را کپی کن یا TXT، SRT یا WebVTT بگیر. دقتش در مرورگر جداگانه روی ۳۷ کلیپ ثابت سنجیده شده است: WER ‏۱۲٫۸۳٪ (بازهٔ ۹۵٪: ۷٫۴۱ تا ۱۸٫۸۵)، در برابر ۱۹٫۶۲٪ برای مدل base فارسیِ Whisper که صفحه پیش‌تر به کار می‌برد. دادهٔ آموزش هیچ‌کدام کامل منتشر نشده، پس نمی‌شود هم‌پوشانی با این کلیپ‌ها را رد کرد ([نتایج مرورگر](benchmarks/README.md#browser-demo-accuracy)).

ربات تلگرام [‎@sokhan_repo_bot](https://t.me/sokhan_repo_bot) موتور Whisper سرور را روی یک Space رایگان ZeroGPU در Hugging Face اجرا می‌کند: پیام صوتی، فایل صوتی یا ویدیوی تا پنج دقیقه بفرست تا متنش را برگرداند؛ برای یک دقیقه یا بیشتر، زیرنویس SRT هم می‌فرستد. در گروه، روی پیام صوتی ریپلای کن و `/text` بفرست. درخواست‌کننده می‌تواند بدون رونویسی دوباره، متن خام، نسخهٔ مطالعه، متن زمان‌دار یا بخش‌های پیشنهادی برای بازشنوی را ببیند و TXT، SRT یا WebVTT بگیرد. متن خام و مرتب‌شده، زمان و امتیاز بخش‌ها تا ۱۰ دقیقه در حافظهٔ ربات می‌مانند؛ دکمهٔ حذف فقط این نسخه را پاک می‌کند، نه پیام‌های تلگرام را. اگر سهمیهٔ GPU کافی نباشد، ربات پیوند دموی مرورگری را می‌دهد و صدایی به آن نمی‌فرستد ([چطور کار می‌کند](bot/space/README.md)). [سنجش دقت ربات](benchmarks/README.md#telegram-bot-accuracy) متن GPU و CPU را روی خوانش‌های کوتاه مقایسه می‌کند، نه روی پیام صوتی تلگرام.

## دقت

نرخ خطای واژه و نویسه (WER و CER) موتورهای سرور روی [مجموعهٔ کنارگذاشتهٔ Common Voice](benchmarks/README.md#held-out-common-voice-set): ۵۰۰ جملهٔ کوتاهِ خوانده‌شده از ۵۰۰ گوینده. هیچ‌یک از این گوینده‌ها در دادهٔ Common Voice که موتور Whisper با آن آموزش دیده نیست و هیچ‌یک از جمله‌ها در دیتاست‌هایی که کارت مدلش نام برده نیامده است. عدد کمتر بهتر است؛ بازه‌ها بازهٔ اطمینان ۹۵ درصدیِ بوت‌استرپ‌اند.

| موتور | WER | بازهٔ ۹۵٪ | CER |
| --- | ---: | ---: | ---: |
| **پیش‌فرض**: بستهٔ `fa` از TinyASR | ۱۰٫۸۷٪ | ۹٫۴۱ تا ۱۲٫۳۵ | ۲٫۵۸٪ |
| Whisper فارسی (`ENGINE=whisper`، ریزتنظیم `large-v3-turbo`) | ۱۳٫۸۳٪ | ۱۲٫۰۶ تا ۱۵٫۶۰ | ۳٫۸۳٪ |
| بستهٔ `en-fa` از TinyASR | ۱۳٫۷۷٪ | ۱۲٫۰۵ تا ۱۵٫۴۰ | ۳٫۶۵٪ |
| `large-v3-turbo` | ۳۵٫۳۱٪ | ۳۲٫۵۸ تا ۳۸٫۳۷ | ۱۲٫۵۳٪ |
| `medium` | ۴۵٫۶۰٪ | ۴۳٫۰۸ تا ۴۸٫۲۳ | ۱۵٫۰۹٪ |
| `small` | ۷۱٫۴۴٪ | ۶۸٫۷۳ تا ۷۴٫۱۱ | ۲۵٫۱۲٪ |

۳٬۴۲۱ واژهٔ مرجع. روی همین کلیپ‌ها، WER موتور پیش‌فرض ۲٫۹۵ واحد کمتر از موتور Whisper بود (بازهٔ جفتی ۹۵٪: ‎-۴٫۲۱ تا ‎-۱٫۶۶) و بستهٔ `en-fa` ‏۰٫۰۶ واحد کمتر از آن (‎-۱٫۵۹ تا ۱٫۴۷)؛ WER موتور Whisper هم ۲۱٫۴۸ واحد کمتر از `large-v3-turbo` بود (۱۹٫۲۷ تا ۲۳٫۹۱). سنجش با workflow ‏[Held-out benchmark](.github/workflows/benchmark-heldout.yml) روی #186 انجام شده ([اجرا](https://github.com/Abolfazlrwm/sokhan/actions/runs/52965266447)، ۲۰۲۶-۱۲-۳۱): موتورهای Whisper با CPU و int8، ‏beam 5 و VAD، و TinyASR با تنظیمات خودش (beam 4 و VAD خودش)، بدون نمره‌دادن به نشانه‌گذاری. [نتیجهٔ هر کلیپ](benchmarks/results/heldout/2026-12-31.json). در اجرای ۲۰۲۶-۱۲-۳۰ روی CPU دیگری، WER موتور Whisper ‏۱۳٫۹۷٪ بود ([چرا این دو فرق دارند](benchmarks/README.md#the-same-result-on-another-cpu)).

کارت مدل TinyASR می‌گوید مدل‌ها عمدتاً با YODAS v3 آموزش دیده‌اند و بقیهٔ داده را نام نمی‌برد؛ پس برخلاف موتور Whisper، نمی‌شد دادهٔ آموزشش را با این کلیپ‌ها مقایسه کرد. پس از سنجش‌های پایین، موتور پیش‌فرض شد ([ADR 0013](docs/adr/0013-tinyasr-default.md)). با `ENGINE=whisper` ریزتنظیم Whisper اجرا می‌شود که زبان‌های دیگری جز فارسی و انگلیسی را هم رونویسی می‌کند و خط‌هایی را که درباره‌شان مطمئن نیست علامت می‌زند.

این‌ها جمله‌های کوتاهِ خوانده‌شده‌اند. دو شرایط سخت‌تر که از همین کلیپ‌ها ساخته و از مسیر خودِ محصول رونویسی شده‌اند، تا وقتی ضبط واقعی نداریم تصویری اولیه می‌دهند (#61). با موتور پیش‌فرض، اگر کلیپ‌ها به فایل‌های ده‌دقیقه‌ای چسبانده شوند، WER ‏۰٫۹۱ واحد بالا می‌رود (بازهٔ ۹۵٪: ۰٫۱۸ تا ۱٫۶۳) و اگر چهار صدای دیگر رویشان پخش شود، در ۲۰ دسی‌بل ۳٫۶۸ واحد و در ۱۰ دسی‌بل ۱۵٫۹۹ واحد؛ موتور Whisper در همین شرایط ۱٫۳۲ و ۵٫۱۴ و ۲۱٫۵۷ واحد بالا رفت. در صفر دسی‌بل، TinyASR برای ۲۴۵ کلیپ از ۵۰۰ کلیپ هیچ متنی برنگرداند، در حالی که Whisper واژه‌های غلط نوشت ([جزئیات](benchmarks/README.md#long-recordings-and-babble)). هیچ‌کدام گفت‌وگو یا جلسهٔ واقعی نیست. OpenAI دادهٔ آموزش مدل‌های چندزبانه را منتشر نمی‌کند و ممکن است Common Voice هم در آن باشد.

## سرعت و حافظه روی CPU

| موتور | ثانیه برای هر دقیقه صدا | حافظهٔ مقیم پس از بارگذاری | بیشینهٔ حافظهٔ مقیم |
| --- | ---: | ---: | ---: |
| **پیش‌فرض**: بستهٔ `fa` از TinyASR | ۲٫۶۶ | ۱۷۷٫۴ مگابایت | ۳۰۸٫۳ مگابایت |
| Whisper فارسی (`ENGINE=whisper`) | ۳۳٫۵۲ | ۱۰۱۱٫۱ مگابایت | ۱۳۸۹٫۴ مگابایت |
| `small` | ۲۲٫۷۴ | ۶۰۴٫۱ مگابایت | ۱۷۲۱٫۲ مگابایت |

سنجش با workflow ‏[Speed benchmark](.github/workflows/benchmark-speed.yml) روی #187 ([اجرا](https://github.com/Abolfazlrwm/sokhan/actions/runs/52969743570)، ۲۰۲۶-۱۲-۳۱) و روی یک runner گیت‌هاب با AMD EPYC 7763 و ۴ هستهٔ مجازی: یک ضبط ۱۰ دقیقه‌ای از همان مراحل رونویسی محصول با تنظیمات پیش‌فرض هر موتور گذشت و میانهٔ سه اجرا گزارش شده است؛ حافظهٔ گزارش‌شده مربوط به کل پردازه است. روی یک runner با Intel Xeon Platinum 8573C، موتور Whisper برای هر دقیقه صدا ۲۴٫۰۱ ثانیه وقت گرفت و بیشینهٔ حافظه‌اش به ۲۱۲۶٫۸ مگابایت رسید ([اجرا](https://github.com/Abolfazlrwm/sokhan/actions/runs/52838729959)). CPU دیگر عدد دیگری می‌دهد، و کلیپ‌های کوتاهِ زیاد برای هر دقیقه صدا گران‌تر از یک ضبط طولانی‌اند ([روش سنجش](benchmarks/README.md#speed-and-memory-on-cpu)).

## نصب روی سرور

پیش‌نیاز: Docker با افزونهٔ compose.

```bash
git clone https://github.com/Abolfazlrwm/sokhan.git
cd sokhan
cp .env.example deploy/.env   # compose reads the .env next to the compose file
# edit deploy/.env and set POSTGRES_PASSWORD to a long random value
docker compose -f deploy/docker-compose.yml up -d --build
```

- داشبورد وب: http://localhost:3000
- API و مستنداتش: http://localhost:8000/docs

worker در اولین رونویسی بستهٔ فارسی TinyASR ‏(۳۴٫۲ مبی‌بایت) و Silero VAD ‏(۱٫۸ مبی‌بایت) را دانلود می‌کند و روی volume ‏`sokhan-data` نگه می‌دارد؛ اولین کار انگلیسی بستهٔ `en-fa` ‏(۲۸٫۷ مبی‌بایت) و اولین کار `auto` مدل tinylid ‏(۳٫۷ مبی‌بایت) را هم اضافه می‌کند. با `ENGINE=whisper` در `deploy/.env` به‌جای آن مدل Whisper را دانلود می‌کند (`WHISPER_MODEL_SIZE`؛ برای ریزتنظیم فارسی ۸۲۵ مگابایت). نصبی که با موتور پیش‌فرض قبلی، یعنی Whisper، کار می‌کرد با ارتقا به TinyASR می‌رود، مگر این‌که `ENGINE=whisper` تنظیم شده باشد. اگر نمی‌خواهی build کنی، ایمیج‌هایی را که برای هر نسخه و هر push به `main` منتشر می‌شوند (`ghcr.io/abolfazlrwm/sokhan-api` و `ghcr.io/abolfazlrwm/sokhan-web`) با `docker compose -f deploy/docker-compose.yml pull` و `up -d --no-build` اجرا کن. با افزودن `--profile telegram`، [ربات تلگرام](bot/README.md) (`ghcr.io/abolfazlrwm/sokhan-bot`) هم بالا می‌آید، به شرط این‌که `TELEGRAM_BOT_TOKEN` و `BOT_API_SECRET` تنظیم شده باشند.

API هنگام شروع، دیتابیس را به نسخهٔ تازه مهاجرت می‌دهد (`AUTO_MIGRATE=true`)؛ پیش از ارتقا بین نسخه‌ها از volume ‏`postgres-data` پشتیبان بگیر. TLS، متریک‌ها، افزایش worker، پشتیبان‌گیری، نگه‌داری داده و CLI مدیریت در [docs/deployment.md](docs/deployment.md) آمده‌اند، نشانه‌های خطا و راه‌حل‌ها در [docs/troubleshooting.md](docs/troubleshooting.md) و همهٔ تنظیمات در [.env.example](.env.example).

## داده و حریم خصوصی

دموی مرورگر صفحه و وزن مدل را دانلود می‌کند؛ صدا را آپلود نمی‌کند. نسخهٔ سرور ضبط‌ها را در `DATA_DIR` و متن‌ها و سابقهٔ مصرف را در دیتابیس خودش نگه می‌دارد. ضبط کارهای تمام‌شده پس از ۷ روز پاک می‌شود و متن‌شان می‌ماند؛ `AUDIO_RETENTION_DAYS` این مدت را تعیین می‌کند و مقدار `0` ضبط‌ها را تا حذف کار نگه می‌دارد. کاربر از صفحهٔ حساب می‌تواند از داده‌هایش خروجی بگیرد یا حسابش را حذف کند. خلاصه‌سازی به‌طور پیش‌فرض خاموش است؛ اگر روشنش کنی، متن رونویسی به سرویس مدل زبانی‌ای که تنظیم کرده‌ای فرستاده می‌شود.

برای سنجش دقت روی ضبط‌های خودت، نمونه‌های نماینده را با اجازهٔ گوینده‌ها روی یک نمونهٔ محلی ارزیابی کن ([ارزیابی خصوصی](benchmarks/README.md#private-evaluation-sets-issue-61)). ضبط‌ها و گزارش خام را خصوصی نگه دار و فقط آمار کلی را منتشر کن.

## مستندات

[معماری](docs/architecture.md) · [استقرار](docs/deployment.md) · [رفع اشکال](docs/troubleshooting.md) · [بنچمارک‌ها](benchmarks/README.md) · [ریزتنظیم مدل](training/README.md) · [راهنمای مشارکت](CONTRIBUTING.fa.md) · [امنیت](SECURITY.md) · [تغییرات](CHANGELOG.md) · [نقشهٔ راه](docs/ROADMAP.md)

## اعتبار مدل‌ها

- **موتور سرور (پیش‌فرض):** بسته‌های زبانی TinyASR از
  [`TelegramMessenger/TinyASR`](https://huggingface.co/TelegramMessenger/TinyASR) و کتابخانهٔ آن
  [`dkaraush/tinyasr`](https://github.com/dkaraush/tinyasr)، هر دو با مجوز Apache-2.0، همراه با tinylid برای
  `auto` و [Silero VAD](https://github.com/snakers4/silero-vad) ‏(MIT) از همان مخزن. کارت مدلش
  می‌گوید مدل‌ها عمدتاً با [YODAS v3](https://huggingface.co/datasets/espnet/yodas3) ‏(CC BY 3.0) آموزش
  دیده‌اند. ایمیج API کتابخانه را از سورس می‌سازد و متن مجوزش را همراهش دارد.
- **موتور سرور (`ENGINE=whisper`) و ربات تلگرام:** [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
  ساختهٔ givia با مجوز [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/)؛ این پروژه آن را
  به قالب CTranslate2 با وزن‌های int8 تبدیل و با نام
  [`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
  منتشر کرده است (تغییرات: فقط قالب فایل و دقت وزن‌ها؛ شناسنامهٔ تبدیل در `conversion.json`
  و دلیل تصمیم در [ADR 0009](docs/adr/0009-persian-default-engine.md)). این مدل برای فارسیِ ایران
  تنظیم شده است؛ برای استقرارهایی که بیشتر انگلیسی دارند `WHISPER_MODEL_SIZE=large-v3-turbo` را بگذارید.
- **دموی مرورگر:** بستهٔ `fa` از TinyASR و کتابخانهٔ آن که به WebAssembly ساخته می‌شود، مثل بالا؛ برای مقایسه
  [`C1Tech/whisper_base_persian`](https://huggingface.co/C1Tech/whisper_base_persian)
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
