# مشارکت در سخن

[English](CONTRIBUTING.md) | **فارسی**

ممنون که به سخن سر زدید. این مخزن یک کیت گفتار به متنِ فارسی است که
می‌شود سلف‌هاستش کرد: یک بک‌اند FastAPI با موتور faster-whisper، یک ورکر
Celery، یک داشبورد Next.js (فارسی‌محور و راست‌به‌چپ)، یک ربات تلگرام
اختیاری، یک پایپ‌لاین فاین‌تیونِ LoRA با نتایجِ اندازه‌گیری‌شده، و یک دموی
عمومیِ مرورگری روی Hugging Face.

## راه‌اندازی محیط توسعه

از محیط مجازی Python (در CI نسخه‌های ۳٫۱۰ تا ۳٫۱۲ آزمایش می‌شوند) و Node 22 استفاده کنید:

    pip install -e "backend[dev]" -e "bot[dev]" -e "mcp-server[dev]"
    cd web && npm ci

وابستگی‌های [آموزش](training/requirements.txt)، [بنچمارک](benchmarks/requirements.txt)
یا [Gradio](space/gradio/requirements.txt) را فقط برای کار روی همان بخش نصب کنید.

## تست‌ها، لینت و نظم کامیت‌ها

از ریشهٔ مخزن اجرا کنید:

    pytest -m "not gpu_optional" backend/tests bot/tests mcp-server/tests training/tests space/gradio/tests
    ruff check backend bot mcp-server training benchmarks space deploy scripts
    ruff format --check backend bot mcp-server training benchmarks space deploy scripts
    mypy --config-file backend/pyproject.toml backend/sokhan
    mypy --config-file bot/pyproject.toml bot/sokhan_bot
    mypy --config-file mcp-server/pyproject.toml mcp-server/sokhan_mcp
    node space/check_demo_ui.js
    cd web && npm run check && npm run build

هوک‌های pre-commit (ruff به‌علاوهٔ چند بررسی پایه) را برای هر کلون یک بار
فعال کنید:

    pip install pre-commit && pre-commit install

پیام کامیت‌ها از Conventional Commits پیروی می‌کنند (`feat:`، `fix:`،
`docs:`، ...) و نسخه‌گذاری پروژه بر اساس Semantic Versioning است؛ هر
تغییری که کاربر می‌بیند یک خط در CHANGELOG.md می‌گیرد.

### تست با PostgreSQL

پیش‌فرض تست‌ها SQLite است. برای PostgreSQL از یک سرور توسعهٔ جداگانه استفاده
کنید، نه سرور عملیاتی. `SOKHAN_TEST_DATABASE_URL` باید آدرس دیتابیس کنترل
**`sokhan_test`** با میزبان مشخص باشد؛ پارامتر `sslmode` اختیاری است. نقش تست
باید روی آن سرور مجوز `CREATEDB` داشته باشد. سپس `make test-postgres` را اجرا کنید.
هر تست برنامه یک دیتابیس با نام تصادفی می‌سازد، مهاجرت را روی همان اجرا می‌کند
و فقط همان دیتابیس را حذف می‌کند. اسکیمای دیتابیس کنترل بازنشانی نمی‌شود و
اتصال‌های دیگران قطع نمی‌شود. خطای مجوز یا پاک‌سازی باعث شکست تست می‌شود، نه
استفاده از یک دیتابیس موجود.

## دموی مرورگری و ورک‌فلوی sync-space

`space/` دموی استاتیکی است که Whisper در آن کاملاً سمتِ مرورگر اجرا
می‌شود (transformers.js). ورک‌فلوی `Sync demo Space` با هر push‌ای که به
`space/` دست بزند، آن را با سکرتِ `HF_TOKEN` در Actions مخزن روی
hf.co/spaces/Abol0pati/sokhan-fa-demo منتشر می‌کند - برای همین دموی
عمومی هیچ‌وقت از `main` عقب نمی‌ماند. `space/gradio/` یک اپ جدا و
سلف‌هاست‌شدنی است که چک‌پوینتِ فاین‌تیون‌شده را با همان تنظیمات موتورِ
محیط production سرو می‌کند؛ این اپ عمداً روی Space عمومی آپلود نمی‌شود
(قیمت‌گذاری ۲۰۲۶ هاگینگ‌فیس، Spaceهای میزبانی‌شدهٔ Gradio/Docker را پشت
اشتراک PRO قفل کرده است).

## قاعدهٔ «اول اندازه‌گیری»

هر ادعایی دربارهٔ دقت (WER، CER، سرعت) که در README، کارت مدل یا
changelog می‌آید باید از `benchmarks/benchmark_wer.py` (یا ارزیابیِ
نوت‌بوک) آمده باشد و فیکسچر و سخت‌افزارش ذکر شده باشد. هیچ عددِ ساختگی
پذیرفته نیست.

## امنیت

گزارش‌های امنیتی را به‌صورت issue عمومی باز نکنید - برای افشای خصوصی
SECURITY.md را ببینید.
