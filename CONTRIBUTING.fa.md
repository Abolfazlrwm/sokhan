# مشارکت در سخن

[English](CONTRIBUTING.md) | **فارسی**

ممنون که به سخن سر زدید. این مخزن یک کیت گفتار به متنِ فارسی است که
می‌شود سلف‌هاستش کرد: یک بک‌اند FastAPI با موتورهای TinyASR و faster-whisper، یک ورکر
Celery، یک داشبورد Next.js (فارسی‌محور و راست‌به‌چپ)، یک ربات تلگرام
اختیاری، یک پایپ‌لاین فاین‌تیونِ LoRA با نتایجِ اندازه‌گیری‌شده، و یک دموی
عمومیِ مرورگری روی Hugging Face.

## راه‌اندازی محیط توسعه

از محیط مجازی Python (در CI نسخه‌های ۳٫۱۰ تا ۳٫۱۲ آزمایش می‌شوند) و Node 22 استفاده کنید:

    pip install -e "backend[dev]" -e "bot[dev]" -e "mcp-server[dev]"
    cd web && npm ci

وابستگی‌های [آموزش](training/requirements.txt)، [بنچمارک](benchmarks/requirements.txt)
یا [Gradio](space/gradio/requirements.txt) را فقط برای کار روی همان بخش نصب کنید.

تست‌ها با یک موتور ساختگی اجرا می‌شوند. برای رونویسی با API یا worker بیرون از Docker، کتابخانهٔ TinyASR را بسازید (به Rust نیاز دارد) و `TINYASR_LIBRARY` را به آن اشاره دهید، یا `ENGINE=whisper` را تنظیم کنید:

    sh backend/scripts/build_tinyasr.sh /tmp/tinyasr
    export TINYASR_LIBRARY=/tmp/tinyasr/target/release/libtinyasr.so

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

`space/` دموی استاتیکی است که Whisper در آن درون مرورگر بازدیدکننده اجرا
می‌شود (transformers.js). ورک‌فلوی `Sync demo Space` با هر push‌ای که به
`space/` دست بزند، آن را با سکرتِ `HF_TOKEN` در Actions مخزن روی
hf.co/spaces/Abol0pati/sokhan-fa-demo منتشر می‌کند؛ برای همین دموی
عمومی همیشه با `main` یکی است. `space/gradio/` یک اپ جدا برای اجرا روی
سرور خودتان است که چک‌پوینتِ فاین‌تیون‌شده را با همان تنظیمات موتورِ
محیط production روی CPU اجرا می‌کند. از ۲۰۲۶ هاگینگ‌فیس Spaceهای Gradio و
Docker روی CPU را فقط برای پلن‌های پولی میزبانی می‌کند؛ حساب رایگان تا دو
Space از نوع Gradio روی ZeroGPU می‌تواند داشته باشد و Space ربات تلگرام
(`bot/space/`، منتشرشده با ورک‌فلوی `Bot Space`) همان‌جا اجرا می‌شود.

## قاعدهٔ «اول اندازه‌گیری»

هر عددی دربارهٔ دقت، سرعت یا حافظه (WER، CER، ثانیهٔ پردازش برای هر دقیقه
صدا، RSS) که در README، کارت مدل یا changelog می‌آید باید از اجرای
workflowهای بنچمارک در CI آمده باشد؛ مجموعهٔ کلیپ‌ها، اجرا و سخت‌افزار ذکر
شود و هر جا بازهٔ اطمینان وجود دارد، بازه هم بیاید. روش سنجش در
[benchmarks/README.md](benchmarks/README.md) آمده است. هیچ عددِ ساختگی
پذیرفته نیست.

## مجوز مشارکت شما

سخن تحت مجوز PolyForm Noncommercial 1.0.0 منتشر می‌شود و استفادهٔ تجاری
از آن مجوز جداگانه‌ای از نگه‌دارنده لازم دارد ([LICENSE](LICENSE)). برای
این‌که هر دو ممکن بمانند، مشارکت‌ها با شرایط زیر پذیرفته می‌شوند. با
فرستادن مشارکت (pull request، وصله، یا کد، متن، داده یا رسانه‌ای که به یک
issue پیوست می‌کنید) می‌پذیرید که:

1. حق نشر مشارکت با خودتان می‌ماند.
2. مشارکت را، مثل بقیهٔ پروژه، تحت مجوز PolyForm Noncommercial 1.0.0
   منتشر می‌کنید.
3. افزون بر آن، به ابوالفضل رنجبران، مجوزدهنده‌ای که در LICENSE نام برده
   شده، مجوزی دائمی، جهانی، غیرانحصاری، بدون حق‌امتیاز و برگشت‌ناپذیر
   می‌دهید تا مشارکت شما را، به‌عنوان بخشی از سخن یا کارهای مبتنی بر آن،
   با هر شرایطی و از جمله شرایط تجاری، استفاده، تکثیر، اصلاح، نمایش و
   توزیع کند و برای آن مجوز فرعی (sublicense) بدهد. همین بند است که
   اجازه می‌دهد مجوز تجاری کل پروژه را پوشش دهد.
4. مجوز بند ۳ هر حق اختراعی را هم که مالک آن هستید یا اختیارش را دارید و
   مشارکت شما را در بر می‌گیرد شامل می‌شود.
5. مشارکت کار خودتان است، یا حق دارید آن را با این شرایط بفرستید. اگر
   کارفرما یا مشتری‌تان بر آن حقی دارد، موافقتش را گرفته‌اید. هر بخشی که
   از جای دیگری آمده با منبع و مجوزش مشخص شده و آن مجوز این شرایط را
   مجاز می‌داند.
6. مشارکت را همان‌گونه که هست و بدون هیچ ضمانتی ارائه می‌کنید.

اگر این شرایط را نمی‌پذیرید، به‌جای فرستادن کد یک issue باز کنید تا دربارهٔ
تغییر گفت‌وگو کنیم. این بخش ترجمهٔ شرایط [CONTRIBUTING.md](CONTRIBUTING.md)
است؛ اگر دو متن با هم فرق داشته باشند، متن انگلیسی ملاک است.

## امنیت

گزارش‌های امنیتی را به‌صورت issue عمومی باز نکنید - برای افشای خصوصی
SECURITY.md را ببینید.
