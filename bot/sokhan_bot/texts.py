"""User-facing strings. The bot speaks Persian; these stay in one place."""

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa_digits(value: object) -> str:
    """Persian numerals for any value — the bot's UI language is Persian."""
    return str(value).translate(_FA_DIGITS)


WELCOME = (
    "سلام! من سخن هستم.\n\n"
    "پیام صوتی یا فایل را برایم بفرست تا متن رونویسی‌شده را برایت بنویسم و "
    "خلاصهٔ کوتاهش را هم کنارش بدهم.\n\n"
    "دستورها:\n"
    "/quota — دیدن پلن و سهمیهٔ این ماه\n"
    "/upgrade — دیدن پلن‌ها و ارتقا به حرفه‌ای\n"
    "/track <شناسه> — دنبال کردن وضعیت یک پردازش\n\n"
    "برای اتصال حساب وب، این کد را در صفحهٔ ورود سخن وارد کن:\n{connect_code}"
)

VOICE_RECEIVED = (
    "دریافت شد! در صف پردازش گذاشتم؛ پیشرفت را در پیام بعدی زنده می‌بینی و "
    "متن هم به‌محض آماده شدن همین‌جا فرستاده می‌شود."
)

# The live-progress message the bot keeps editing while a job runs.
PROGRESS_LINE = "{bar} {percent}٪\nوضعیت: {status}"

TRANSCRIPT_READY = "متن رونویسی آماده شد:\n\n{transcript}"

# Long transcripts arrive as one .txt file instead of a burst of messages.
TRANSCRIPT_READY_FILE = (
    "متن رونویسی آماده شد؛ چون طولانی است ({chars} نویسه)، متن کامل در این فایل است."
)

TRANSCRIPT_EMPTY = (
    "پردازش تمام شد ولی متنی استخراج نشد؛ احتمالاً صدا یا بسیار کوتاه بود یا گفتاری نداشت."
)

NOTIFY_FAILED = "پردازش این فایل ناموفق بود: {error}"

NOTIFY_TIMEOUT = (
    "پردازش شناسهٔ {job_id} بیش از شش ساعت طول کشید و دیگر دنبالش را نمی‌گیرم؛ "
    "با /track {job_id} وضعیت را خودت بررسی کن."
)

JOB_FAILED = "پردازش این فایل ناموفق بود: {error}"

SUMMARY_BUTTON = "خلاصه"
WEB_ARCHIVE_BUTTON = "مشاهده در وب"

SUMMARY_NOT_READY = "خلاصه هنوز آماده نیست؛ کمی بعد دوباره امتحان کن."
SUMMARY_DISABLED = "خلاصه‌سازی روی این سرور فعال نیست."

QUOTA_LINE = (
    "پلن: {plan}\n"
    "مصرف این ماه: {used} دقیقه از {limit} دقیقه.\n"
    "باقی‌مانده: {remaining} دقیقه.\n"
    "حداکثر طول هر فایل: {max_file} دقیقه."
)

PLAN_LABELS = {"free": "رایگان", "pro": "حرفه‌ای"}

UNKNOWN_JOB = "چنین پردازشی پیدا نشد."

NEED_START = "اول با /start حساب را وصل کن."

QUOTA_EXHAUSTED = (
    "سهمیهٔ ماهانهٔ پلنت تمام شده است؛ از ابتدای ماهٔ بعد دوباره می‌توانی استفاده کنی.\n"
    "برای سهمیهٔ بیشتر و فایل‌های طولانی‌تر، /upgrade را ببین."
)

FILE_TOO_LONG = (
    "این فایل {file_minutes} دقیقه است؛ در پلن فعلی حداکثر {max_file} دقیقه برای "
    "هر فایل مجاز است.\nبرای فایل‌های طولانی‌تر، /upgrade را ببین."
)

UPGRADE_HEADER = "پلن‌های سخن:"

UPGRADE_PLAN_LINE = "• پلن {title}: هر فایل تا {max_file} دقیقه، {monthly} دقیقه در ماه"

UPGRADE_FOOTER = (
    "برای فعال‌سازی پلن حرفه‌ای، هزینهٔ اشتراک را با مدیر سرویس تسویه کن تا "
    "اشتراکت به حساب‌ت متصل شود. وضعیت پلنت را با /quota ببین."
)

RATE_LIMITED = "کمی آهسته‌تر! لطفاً چند ثانیهٔ دیگر دوباره امتحان کن."

SERVER_UNREACHABLE = "اتصال به سرور سخن برقرار نشد؛ کمی بعد دوباره امتحان کن."

DOWNLOAD_FAILED = "دانلود فایل ممکن نشد؛ دوباره امتحان کن."

# Telegram's Bot API lets bots download files up to 20 MB only.
FILE_TOO_BIG_FOR_TELEGRAM = (
    "حجم این فایل {size_mb} مگابایت است، ولی تلگرام به ربات‌ها فقط اجازهٔ دریافت "
    "فایل‌های تا ۲۰ مگابایت را می‌دهد.\n"
    "فایل‌های بزرگ‌تر را از داشبورد وب سخن بارگذاری کن:\n{web_url}"
)

UNSUPPORTED_FILE = (
    "این فایل صوتی یا ویدیویی نیست. پیام صوتی، فایل صوتی (mp3، m4a، wav، ogg، "
    "opus، flac) یا ویدیو بفرست."
)

CORRUPTED_AUDIO = "این فایل خوانده نشد؛ ممکن است خراب باشد یا قالبش پشتیبانی نشود."

UPLOAD_TOO_LARGE = "حجم این فایل از سقف مجاز سرور بیشتر است."

INVALID_JOB_ID = "شناسهٔ پردازش معتبر نیست؛ باید همان شناسه‌ای باشد که ربات فرستاده است."

STATUS_LABELS = {
    "queued": "در صف",
    "processing": "در حال پردازش",
    "completed": "آماده",
    "failed": "ناموفق",
}
