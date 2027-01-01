"""Webhook updates, a FIFO transcription worker and short-lived file exports.

One chat can have one recording pending. Two short recordings already in
line can share a GPU allocation; each still gets its own status and replies.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import queue
import re
import secrets
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import httpx
import reading
from reading import Line
from sokhan.core.formats import to_srt, to_txt, to_vtt
from sokhan_bot.split import split_message
from sokhan_bot.texts import fa_digits

logger = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
# A request is sent again after a dropped connection or a 502, 503 or 504,
# never after Telegram's own refusal. A message whose answer was lost may
# then arrive twice, which is better than a transcript that never arrives.
ATTEMPTS = 3
GATEWAY_ERRORS = frozenset({502, 503, 504})
# The Bot API lets a bot download files up to 20 MB.
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
# A recording at least this long also gets its transcript as SRT subtitles.
SUBTITLE_SECONDS = 60
PAIR_SECONDS = 60
DEMO_URL = "https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo"
EXPORT_TTL = 600
MAX_EXPORTS = 64
PAGE_SIZE = 6
# Telegram sends an update again when the Space answered it late; the ids of
# the last ones handled are kept so that a file is not transcribed twice.
SEEN_UPDATES = 500
# What is left of the GPU quota is offered only for a recording at least this long.
MIN_SECONDS_THAT_FIT = 5

WELCOME = (
    "سلام! پیام صوتی، فایل صوتی یا ویدیوی تا {minutes} دقیقه بفرست تا متن فارسی‌اش را "
    "بنویسم. برای صدای یک دقیقه یا بلندتر، زیرنویس SRT با زمان‌بندی هم می‌فرستم.\n\n"
    "در گروه، در پاسخ به پیام صوتی /text بفرست. متن و فایل برای همهٔ اعضا قابل مشاهده‌اند.\n\n"
    "زیر متن، نسخهٔ خام، مطالعه یا زمان‌دار را انتخاب کن یا TXT، SRT و WebVTT بگیر. "
    "اگر بخشی نیاز به بررسی داشته باشد، دکمهٔ بازشنوی زمانش را نشان می‌دهد.\n\n"
    "در گفت‌وگوی خصوصی، «ویرایش بخش» را بزن و متن درست را در پاسخ به پیام ربات بفرست. "
    "تا وقتی فایل در صف است، می‌توانی نوبتت را ببینی یا آن را لغو کنی.\n\n"
    "متن خام و مرتب‌شده با زمان‌بندی تا ۱۰ دقیقه "
    "در حافظهٔ ربات می‌ماند؛ می‌توانی زودتر هم پاکش کنی.\n\n"
    "این ربات مدل Whisper فارسی سخن را روی سهمیهٔ رایگان "
    "GPU در Hugging Face اجرا می‌کند؛ اگر سهمیه تمام شود، خبر می‌دهد.\n\n"
    "کد و نتایج سنجش: https://github.com/Abolfazlrwm/sokhan"
)
QUEUED = "پیش از تو {ahead} فایل در صف است؛ نوبتت که برسد، متن همین‌جا می‌آید."
WORKING = "در حال تبدیل {length}صدا به متن…"
TOO_LONG = "این فایل بیشتر از {minutes} دقیقه است؛ فایل کوتاه‌تری بفرست."
TOO_BIG = "حجم این فایل بیشتر از ۲۰ مگابایت است و تلگرام اجازهٔ دریافتش را به ربات نمی‌دهد."
UNSUPPORTED = "فقط پیام صوتی، فایل صوتی یا ویدیو را می‌توانم به متن تبدیل کنم."
GROUP_HOW = (
    "در پاسخ به پیام صوتی، فایل صوتی یا ویدیو /text بفرست. متن و فایل در گروه منتشر می‌شوند. "
    "برای دریافت فایل، متن تا ۱۰ دقیقه در حافظهٔ ربات می‌ماند."
)
STILL_WORKING = "هنوز یک فایل از این گفت‌وگو در حال تبدیل است؛ وقتی متنش رسید، بعدی را بفرست."
BUSY = "الان چند فایل در صف است؛ چند دقیقهٔ دیگر دوباره بفرست."
EMPTY = "در این صدا گفتاری پیدا نشد."
SUBTITLES = "زیرنویس با زمان‌بندی (SRT)"
QUOTA = "سهمیهٔ رایگان GPU فعلاً تمام شده است و حداکثر تا یک روز دیگر دوباره پر می‌شود."
QUOTA_SHORTER = (
    "از سهمیهٔ رایگان GPU فقط برای صدایی تا {length} جا مانده است؛ "
    "فایل کوتاه‌تری بفرست یا بعداً دوباره امتحان کن."
)
FAILED = "تبدیل این فایل انجام نشد؛ دوباره امتحان کن."

# What Telegram shows before a chat starts (setMyDescription, up to 512
# characters) and on the bot's profile (setMyShortDescription, up to 120).
# The deploy job sets them, and the command menus, from here.
DESCRIPTION = (
    "پیام صوتی، فایل صوتی یا ویدیوی فارسی بفرست تا متنش را بنویسم. برای صدای یک دقیقه یا "
    "بلندتر، زیرنویس SRT با زمان‌بندی هم می‌فرستم. در گروه، روی پیام صوتی ریپلای کن "
    "و /text بفرست.\n\n"
    "برای دریافت فایل، متن تا ۱۰ دقیقه در حافظهٔ ربات می‌ماند. "
    "کد و نتایج سنجش: https://github.com/Abolfazlrwm/sokhan"
)
SHORT_DESCRIPTION = "تبدیل گفتار فارسی به متن و زیرنویس؛ دریافت TXT، SRT و WebVTT در تلگرام"
PRIVATE_COMMANDS = ({"command": "start", "description": "راهنما"},)
GROUP_COMMANDS = (
    {"command": "text", "description": "تبدیل پیام صوتی ریپلای‌شده به متن"},
    {"command": "help", "description": "راهنما"},
)

# ZeroGPU's refusal names the request and what is left:
# "You have exceeded your free GPU quota (17 s requested vs. 9 s left)."
_QUOTA_LEFT = re.compile(r"(\d+)\s*s requested vs\.\s*(\d+)\s*s left")


def too_long(max_seconds: int) -> str:
    return TOO_LONG.format(minutes=fa_digits(max_seconds // 60))


def duration_text(seconds: int) -> str:
    """'۴۲ ثانیه', '۳ دقیقه' or '۳ دقیقه و ۵ ثانیه'."""
    minutes, seconds = divmod(seconds, 60)
    if not minutes:
        return f"{fa_digits(seconds)} ثانیه"
    if not seconds:
        return f"{fa_digits(minutes)} دقیقه"
    return f"{fa_digits(minutes)} دقیقه و {fa_digits(seconds)} ثانیه"


def working(seconds: int | None) -> str:
    return WORKING.format(length=f"{duration_text(seconds)} " if seconds else "")


def quota_left(message: str) -> int | None:
    """The GPU seconds ZeroGPU says are left, from its refusal; None if it does not say."""
    match = _QUOTA_LEFT.search(message)
    return int(match.group(2)) if match else None


def quota_message(seconds_that_fit: int) -> str:
    """The refusal for an exhausted quota, offering what is left when it is worth it."""
    if seconds_that_fit >= MIN_SECONDS_THAT_FIT:
        return QUOTA_SHORTER.format(length=duration_text(seconds_that_fit))
    return QUOTA


def webhook_secret(bot_token: str) -> str:
    """The secret Telegram sends with each update, derived from the bot token.

    The Space and the deploy job compute it on their own, so there is no
    second secret to keep in step with the first.
    """
    return hmac.new(bot_token.encode("utf-8"), b"sokhan-webhook", hashlib.sha256).hexdigest()


def command_of(text: str, username: str) -> str | None:
    """The command a message starts with ("text" for "/text@sokhan_repo_bot"), or None.

    A command addressed to another bot is None; so is any addressed command
    while the bot does not know its own name yet.
    """
    if not text.startswith("/"):
        return None
    name, _, addressee = text.split(maxsplit=1)[0][1:].partition("@")
    if addressee and addressee.lower() != username.lower():
        return None
    return name.lower()


class Refused(Exception):
    """A transcription that did not run, with the text to send instead."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


class QuotaRefused(Refused):
    pass


def audio_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as audio:
        while block := audio.read(65536):
            digest.update(block)
    return digest.hexdigest()


def checked_pair(first: Path, second: Path, results: list[dict]) -> list[list[dict]]:
    # Validate both identities before sending either transcript to Telegram.
    for path, result in zip((first, second), results, strict=True):
        if audio_digest(path) != result["sha256"]:
            raise ValueError("paired result does not match its recording")
    return [result["segments"] for result in results]


class BotApiError(Exception):
    pass


@dataclass(frozen=True)
class Media:
    file_id: str
    seconds: int | None
    size: int | None


@dataclass(frozen=True)
class Job:
    chat_id: int
    message_id: int  # the message that holds the audio; every answer replies to it
    media: Media
    requester: int | None = None
    ticket: str = field(default_factory=lambda: secrets.token_urlsafe(12), compare=False)

    @property
    def short(self) -> bool:
        return self.media.seconds is not None and 0 < self.media.seconds <= PAIR_SECONDS


def find_media(message: dict) -> Media | None:
    """The audio of a message: voice, audio, video note, video, or an audio or video file."""
    for kind in ("voice", "audio", "video_note", "video"):
        item = message.get(kind)
        if item:
            return Media(item["file_id"], item.get("duration"), item.get("file_size"))
    document = message.get("document")
    if document and str(document.get("mime_type") or "").startswith(("audio/", "video/")):
        return Media(document["file_id"], None, document.get("file_size"))
    return None


def refusal_for(media: Media, max_seconds: int) -> str | None:
    """Why a file cannot be transcribed, judged from what Telegram reports; None if it can."""
    if media.size is not None and media.size > MAX_DOWNLOAD_BYTES:
        return TOO_BIG
    if media.seconds is not None and media.seconds > max_seconds:
        return too_long(max_seconds)
    return None


def reply(chat_id: int, text: str, message_id: int | None = None) -> dict:
    """A sendMessage call, in the form a webhook response can carry."""
    call: dict = {"method": "sendMessage", "chat_id": chat_id, "text": text}
    if message_id is not None:
        call["reply_parameters"] = {"message_id": message_id, "allow_sending_without_reply": True}
    return call


def edit(chat_id: int, message_id: int, text: str) -> dict:
    return {"method": "editMessageText", "chat_id": chat_id, "message_id": message_id, "text": text}


def document(chat_id: int, name: str, content: bytes, caption: str, message_id: int) -> dict:
    """A sendDocument call with the file itself, sent as a multipart upload."""
    return {
        "method": "sendDocument",
        "chat_id": chat_id,
        "document": (name, content),
        "caption": caption,
        "reply_parameters": {"message_id": message_id, "allow_sending_without_reply": True},
    }


class BotApi:
    """The Bot API methods the worker needs. Errors never carry a URL, which holds the token."""

    def __init__(
        self, token: str, http: httpx.Client | None = None, retry_delay_seconds: float = 2.0
    ) -> None:
        self._base = f"{API_ROOT}/bot{token}"
        self._files = f"{API_ROOT}/file/bot{token}"
        self._http = http or httpx.Client(timeout=60)
        self._retry_delay = retry_delay_seconds

    def _send(self, method: str, url: str, **options: Any) -> httpx.Response:
        attempt = 1
        while True:
            try:
                response = self._http.request(method, url, **options)
                if response.status_code not in GATEWAY_ERRORS or attempt == ATTEMPTS:
                    return response
            except httpx.TransportError:
                if attempt == ATTEMPTS:
                    raise
            time.sleep(self._retry_delay * attempt)
            attempt += 1

    @staticmethod
    def _result(method: str, response: httpx.Response) -> Any:
        try:
            body = response.json()
        except ValueError:
            raise BotApiError(f"{method}: HTTP {response.status_code}, not JSON") from None
        if not body.get("ok"):
            reason = body.get("description") or f"HTTP {response.status_code}"
            raise BotApiError(f"{method}: {reason}")
        return body["result"]

    def call(self, method: str, **params: object) -> Any:
        return self._result(method, self._send("POST", f"{self._base}/{method}", json=params))

    def send(self, call: dict) -> Any:
        """Make a call built by reply(), edit() or document(); returns Telegram's result."""
        params = dict(call)
        method = params.pop("method")
        if "document" not in params:
            return self.call(method, **params)
        name, content = params.pop("document")
        fields = {
            key: json.dumps(value) if isinstance(value, dict) else str(value)
            for key, value in params.items()
        }
        response = self._send(
            "POST", f"{self._base}/{method}", data=fields, files={"document": (name, content)}
        )
        return self._result(method, response)

    def download(self, file_id: str, target: Path) -> None:
        """Save a file of at most MAX_DOWNLOAD_BYTES, read whole so that a retry starts clean."""
        file_path = self.call("getFile", file_id=file_id)["file_path"]
        response = self._send("GET", f"{self._files}/{file_path}")
        if response.status_code != 200:
            raise BotApiError(f"file download answered {response.status_code}")
        target.write_bytes(response.content)


FORMATS = {"txt": ("TXT", to_txt), "srt": ("SRT", to_srt), "vtt": ("WebVTT", to_vtt)}
VIEWS = {
    "raw": ("متن خام", reading.raw),
    "read": ("مطالعه", reading.paragraphs),
    "timed": ("زمان‌دار", reading.timed),
    "review": ("بازشنوی", reading.review),
}
EXPIRED = "نسخهٔ موقت در دسترس نیست. برای دریافت فایل دوباره درخواست تبدیل بده."
REMOVED = "نسخهٔ موقت از حافظهٔ ربات پاک شد. پیام‌های تلگرام تغییری نکردند."
NOT_OWNER = "فقط درخواست‌کننده می‌تواند از این دکمه‌ها استفاده کند."


@dataclass
class Export:
    chat: int
    requester: int
    source: int
    segments: tuple[Line, ...]
    expires: float
    timer: threading.Timer
    pending: bool = False
    prompt: tuple[int, int] | None = None
    undo: tuple[int, Line] | None = None
    revision: int = 0

    def replace_line(self, index: int, line: Line) -> None:
        self.segments = (*self.segments[:index], line, *self.segments[index + 1 :])
        self.prompt = None
        self.revision += 1


class Exports:
    """Keep only timed text in RAM. The send queue holds keys, not copies of the text."""

    def __init__(self) -> None:
        self._items: dict[str, Export] = {}
        self._lock = threading.Lock()
        self._outbox: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=16)

    def _discard(self, key: str) -> None:
        item = self._items.pop(key, None)
        if item:
            item.timer.cancel()

    def forget(self, key: str) -> None:
        with self._lock:
            self._discard(key)

    def keyboard(self, job: Job, segments: Sequence[Line]) -> dict:
        key = secrets.token_urlsafe(16)
        timer = threading.Timer(EXPORT_TTL, self.forget, args=(key,))
        timer.daemon = True
        item = Export(
            job.chat_id,
            job.requester or job.chat_id,
            job.message_id,
            tuple(segments),
            time.monotonic() + EXPORT_TTL,
            timer,
        )
        with self._lock:
            if len(self._items) >= MAX_EXPORTS:
                self._discard(next(iter(self._items)))
            self._items[key] = item
        timer.start()
        count = sum(line.review for line in segments)
        views = [
            [
                {"text": VIEWS[name][0], "callback_data": f"{name}:{key}"}
                for name in ("raw", "read", "timed")
            ]
        ]
        if count:
            views.append(
                [{"text": f"بازشنوی {fa_digits(count)} بخش", "callback_data": f"review:{key}"}]
            )
        if job.chat_id > 0:
            views.append([{"text": "ویرایش بخش", "callback_data": f"page0:{key}"}])
        return {
            "inline_keyboard": [
                [
                    {"text": label, "callback_data": f"{ext}:{key}"}
                    for ext, (label, _) in FORMATS.items()
                ],
                *views,
                [{"text": "حذف نسخهٔ موقت · حداکثر ۱۰ دقیقه", "callback_data": f"forget:{key}"}],
            ]
        }

    def request(self, query: dict) -> str:
        action, _, key = query.get("data", "").partition(":")
        chat = query.get("message", {}).get("chat", {}).get("id")
        with self._lock:
            item = self._items.get(key)
            if not item or item.expires <= time.monotonic() or item.chat != chat:
                return EXPIRED
            if query["from"]["id"] != item.requester:
                return NOT_OWNER
            if action == "forget":
                self._discard(key)
                return REMOVED
            if action == "review" and not any(line.review for line in item.segments):
                return "بخشی برای بازشنوی پیشنهاد نشده است."
            if item.pending:
                return "ارسال قبلی هنوز تمام نشده است."
            if action not in FORMATS and action not in VIEWS:
                match = re.fullmatch(r"(page|line|undo)([0-9]{1,6})", action)
                if chat <= 0 or not match:
                    return EXPIRED
                number = int(match[2])
                if match[1] == "undo":
                    if not item.undo or number != item.revision:
                        return "این ویرایش دیگر قابل بازگردانی نیست."
                    item.replace_line(*item.undo)
                    item.undo = None
                    return "آخرین ویرایش برگردانده شد. فایل را دوباره بگیر."
                if number >= len(item.segments):
                    return EXPIRED
            try:
                self._outbox.put_nowait((key, action))
            except queue.Full:
                return "صف ارسال پر است؛ کمی بعد دوباره بزن."
            item.pending = True
            return "نتیجه را به همین گفت‌وگو می‌فرستم."

    def correction(self, message: dict) -> dict | None:
        chat = message["chat"]["id"]
        target = message["reply_to_message"]["message_id"]
        with self._lock:
            for key, item in self._items.items():
                if item.chat != chat or not item.prompt or item.prompt[0] != target:
                    continue
                if item.requester != message.get("from", {}).get("id"):
                    return reply(chat, NOT_OWNER)
                if item.expires <= time.monotonic():
                    return reply(chat, EXPIRED)
                if item.pending:
                    return reply(chat, "پس از پایان ارسال، دوباره به همان پیام پاسخ بده.")
                text = " ".join(message["text"].split())
                if not text or len(text) > 1000:
                    return reply(
                        chat, "متن خالی یا بلند است. در پاسخ به همان پیام تا ۱۰۰۰ نویسه بفرست."
                    )
                index = item.prompt[1]
                old = item.segments[index]
                if text == old.text:
                    return reply(chat, "متن تغییری نکرد. برای اصلاح، به همان پیام پاسخ بده.")
                item.undo = (index, old)
                item.replace_line(index, replace(old, text=text, review=False, confidence=None))
                response = reply(
                    chat,
                    f"بخش {fa_digits(index + 1)} اصلاح شد. فایل‌ها را دوباره بگیر.\n\n{text}",
                    item.source,
                )
                response["reply_markup"] = {
                    "inline_keyboard": [
                        [
                            {
                                "text": "برگرداندن ویرایش",
                                "callback_data": f"undo{item.revision}:{key}",
                            },
                            {
                                "text": "ویرایش بخش",
                                "callback_data": f"page{index // PAGE_SIZE * PAGE_SIZE}:{key}",
                            },
                        ],
                        [
                            {"text": label, "callback_data": f"{ext}:{key}"}
                            for ext, (label, _) in FORMATS.items()
                        ],
                    ]
                }
                return response
        return None

    def _editor(self, api: BotApi, item: Export, key: str, action: str) -> None:
        start = int(action[4:])
        if action.startswith("line"):
            line = item.segments[start]
            prompt = reply(
                item.chat,
                f"بخش {fa_digits(start + 1)} · متن درست را در پاسخ به همین پیام بفرست.\n\n"
                f"{line.text[:1600]}",
                item.source,
            )
            prompt["reply_markup"] = {
                "force_reply": True,
                "input_field_placeholder": "متن درست این بخش",
            }
            sent = api.send(prompt)
            with self._lock:
                item.prompt = (sent["message_id"], start)
            return
        rows = []
        for index, line in enumerate(item.segments[start : start + PAGE_SIZE], start):
            label = f"{fa_digits(index + 1)} · [{reading.timestamp(line)}] {line.text[:36]}"
            rows.append([{"text": label, "callback_data": f"line{index}:{key}"}])
        nav = []
        if start >= PAGE_SIZE:
            nav.append({"text": "قبلی", "callback_data": f"page{start - PAGE_SIZE}:{key}"})
        if start + PAGE_SIZE < len(item.segments):
            nav.append({"text": "بعدی", "callback_data": f"page{start + PAGE_SIZE}:{key}"})
        if nav:
            rows.append(nav)
        menu = reply(
            item.chat,
            "بخش را انتخاب کن. فقط نسخهٔ موقت و دریافت‌های بعدی تغییر می‌کنند؛ متن خام ثابت می‌ماند.",
            item.source,
        )
        menu["reply_markup"] = {"inline_keyboard": rows}
        api.send(menu)

    def send_next(self, api: BotApi) -> None:
        key, ext = self._outbox.get()
        with self._lock:
            item = self._items.get(key)
            if not item or item.expires <= time.monotonic():
                return
        try:
            if ext.startswith(("page", "line")):
                self._editor(api, item, key, ext)
                return
            if ext in VIEWS:
                label, view = VIEWS[ext]
                for part in split_message(f"{label}\n\n{view(item.segments)}"):
                    api.send(reply(item.chat, part, item.source))
                return
            label, render = FORMATS[ext]
            data = render(item.segments).encode("utf-8")
            api.send(document(item.chat, f"sokhan.{ext}", data, label, item.source))
        except Exception:
            logger.warning("export delivery failed")
            try:
                api.send(reply(item.chat, "ارسال انجام نشد؛ دوباره دکمه را بزن.", item.source))
            except Exception:
                logger.warning("could not send the export error")
        finally:
            with self._lock:
                item.pending = False

    def serve(self, api: BotApi) -> None:
        while True:
            self.send_next(api)


class Bot:
    """Handle updates immediately; leave transcription and delivery to workers."""

    def __init__(
        self,
        api: BotApi,
        transcribe: Callable[[Path], Sequence[Line]],
        max_seconds: int,
        queue_size: int = 20,
        username: str = "",
        pair: Callable[[Path, Path], Sequence[Sequence[Line]] | None] | None = None,
    ) -> None:
        self.api = api
        self.max_seconds = max_seconds
        # The bot's own name, from getMe; until it is known, only unaddressed commands count.
        self.username = username
        self._transcribe = transcribe
        self._pair = pair
        self.exports = Exports()
        self._queue: deque[Job] = deque(maxlen=queue_size)
        self._pending: dict[int, Job] = {}
        self._seen: deque[int] = deque(maxlen=SEEN_UPDATES)
        self._lock = threading.Condition()

    def start(self) -> None:
        threading.Thread(target=self.exports.serve, args=(self.api,), daemon=True).start()
        threading.Thread(target=self._work, name="transcriber", daemon=True).start()

    def handle(self, update: dict) -> dict | None:
        """The webhook answer to an update: a Bot API call, or None to stay silent."""
        if self._seen_before(update.get("update_id")):
            return None
        if query := update.get("callback_query"):
            return {
                "method": "answerCallbackQuery",
                "callback_query_id": query["id"],
                "text": self._queue_action(query)
                if query.get("data", "").startswith(("place:", "cancel:"))
                else self.exports.request(query),
            }
        message = update.get("message")
        if not message:
            return None
        chat_type = message.get("chat", {}).get("type")
        if chat_type == "private":
            return self._private(message)
        if chat_type in ("group", "supergroup"):
            return self._group(message)
        return None

    def _seen_before(self, update_id: int | None) -> bool:
        if update_id is None:
            return False
        with self._lock:
            if update_id in self._seen:
                return True
            self._seen.append(update_id)
            return False

    def _private(self, message: dict) -> dict | None:
        chat_id = message["chat"]["id"]
        command = command_of(message.get("text") or "", self.username)
        if command in ("start", "help"):
            return reply(chat_id, WELCOME.format(minutes=fa_digits(self.max_seconds // 60)))
        if message.get("text") and message.get("reply_to_message") and not command:
            return self.exports.correction(message) or reply(
                chat_id, "برای ویرایش، «ویرایش بخش» را بزن و به آخرین پیام همان بخش پاسخ بده."
            )
        source = message.get("reply_to_message") if command == "text" else message
        media = find_media(source or {})
        if source is None or media is None:
            return reply(chat_id, UNSUPPORTED)
        return self._accept(Job(chat_id, source["message_id"], media), message["message_id"])

    def _group(self, message: dict) -> dict | None:
        """/text in reply to a recording; /start and /help get the how-to, the rest nothing."""
        command = command_of(message.get("text") or "", self.username)
        chat_id = message["chat"]["id"]
        if command in ("start", "help"):
            return reply(chat_id, GROUP_HOW, message["message_id"])
        if command != "text":
            return None
        source = message.get("reply_to_message")
        media = find_media(source or {})
        if source is None or media is None:
            return reply(chat_id, GROUP_HOW, message["message_id"])
        requester = None if message.get("sender_chat") else message.get("from", {}).get("id")
        return self._accept(
            Job(chat_id, source["message_id"], media, requester), message["message_id"]
        )

    def _accept(self, job: Job, request_id: int) -> dict | None:
        refusal = refusal_for(job.media, self.max_seconds)
        if refusal:
            return reply(job.chat_id, refusal, request_id)
        with self._lock:
            if job.chat_id in self._pending:
                return reply(job.chat_id, STILL_WORKING, request_id)
            ahead = len(self._pending)
            if len(self._queue) == self._queue.maxlen:
                return reply(job.chat_id, BUSY, request_id)
            self._queue.append(job)
            self._pending[job.chat_id] = job
            self._lock.notify()
        if not ahead:
            return None
        response = reply(job.chat_id, QUEUED.format(ahead=fa_digits(ahead)), job.message_id)
        if job.chat_id > 0 or job.requester is not None:
            response["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {"text": "وضعیت صف", "callback_data": f"place:{job.ticket}"},
                        {"text": "لغو درخواست", "callback_data": f"cancel:{job.ticket}"},
                    ]
                ]
            }
        return response

    def _queue_action(self, query: dict) -> str:
        action, _, ticket = query["data"].partition(":")
        chat = query.get("message", {}).get("chat", {}).get("id")
        with self._lock:
            job = self._pending.get(chat)
            if not job or job.ticket != ticket:
                return "این درخواست دیگر در صف نیست."
            if query["from"]["id"] != (job.requester or chat):
                return NOT_OWNER
            # The worker claims both jobs under this lock before downloading either.
            if job not in self._queue:
                return "پردازش شروع شده است و دیگر نمی‌توان آن را لغو کرد."
            if action == "cancel":
                self._queue.remove(job)
                del self._pending[chat]
                return "درخواست لغو شد. فایل را دریافت نکردم."
            active = len(self._pending) - len(self._queue)
            ahead = active + self._queue.index(job)
            return QUEUED.format(ahead=fa_digits(ahead)) if ahead else "نوبت بعدی توست."

    def _take(self) -> list[Job]:
        with self._lock:
            self._lock.wait_for(lambda: bool(self._queue))
            first = self._queue.popleft()
            if self._pair and first.short and self._queue and self._queue[0].short:
                return [first, self._queue.popleft()]
            return [first]

    def _work(self) -> None:
        while True:
            jobs = self._take()
            try:
                self._answer(*jobs)
            except Exception:
                logger.error("could not answer queued recordings")
            finally:
                with self._lock:
                    for job in jobs:
                        del self._pending[job.chat_id]
                del jobs

    def _answer(self, *jobs: Job) -> None:
        statuses = [self._post_status(job) for job in jobs]
        for job, status, outcome in zip(jobs, statuses, self._decode(jobs), strict=True):
            try:
                for call in self._calls(job, status, outcome):
                    self._deliver(job, call)
            except Exception:
                logger.warning("could not deliver one transcript")

    def _deliver(self, job: Job, call: dict) -> None:
        try:
            self.api.send(call)
        except BotApiError:
            if call["method"] != "editMessageText":
                raise
            fresh = reply(job.chat_id, call["text"], job.message_id)
            if "reply_markup" in call:
                fresh["reply_markup"] = call["reply_markup"]
            self.api.send(fresh)

    def _decode(self, jobs: Sequence[Job]) -> list[Sequence[Line] | Refused]:
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index, job in enumerate(jobs):
                path = Path(directory) / f"audio-{index}"
                try:
                    self.api.download(job.media.file_id, path)
                    paths.append(path)
                except Exception:
                    paths.append(None)
            if self._pair and len(paths) == 2 and all(paths):
                try:
                    pair = self._pair(*paths)
                    if pair is not None and len(pair) == 2:
                        return list(pair)
                except QuotaRefused as refusal:
                    return [refusal, refusal]
                except Exception:
                    logger.warning("pair unavailable; trying recordings independently")
            return [self._single(path) for path in paths]

    def _single(self, path: Path | None) -> Sequence[Line] | Refused:
        if path is None:
            return Refused(FAILED)
        try:
            return self._transcribe(path)
        except Refused as refused:
            return refused
        except Exception:
            logger.warning("transcription failed")
            return Refused(FAILED)

    def _post_status(self, job: Job) -> int | None:
        """The message that says the file is being transcribed and later becomes its text."""
        call = reply(job.chat_id, working(job.media.seconds), job.message_id)
        try:
            return self.api.send(call)["message_id"]
        except Exception:
            logger.warning("could not post the status message")
            return None

    def _calls(self, job: Job, status: int | None, outcome: Sequence[Line] | Refused) -> list[dict]:
        if isinstance(outcome, Refused):
            text = outcome.text
            if isinstance(outcome, QuotaRefused):
                text += (
                    "\n\nراه دیگر: صدا را ذخیره کن و در مرورگر انتخاب کن. ربات فایلی منتقل نمی‌کند."
                )
            call = self._first(job, status, text)
            if isinstance(outcome, QuotaRefused):
                call["reply_markup"] = {
                    "inline_keyboard": [[{"text": "تبدیل روی دستگاه با TinyASR", "url": DEMO_URL}]]
                }
            return [call]
        segments = outcome
        text = " ".join(segment.text for segment in segments).strip()
        parts = split_message(text) or [EMPTY]
        calls = [self._first(job, status, parts[0])]
        if text and (job.chat_id > 0 or job.requester is not None):
            calls[0]["reply_markup"] = self.exports.keyboard(job, segments)
        # Every part replies to the recording, so that in a busy group (or a
        # forum topic) the parts stay with the message they belong to.
        calls += [reply(job.chat_id, part, job.message_id) for part in parts[1:]]
        seconds = job.media.seconds or (segments[-1].end if segments else 0)
        if text and seconds >= SUBTITLE_SECONDS:
            subtitles = to_srt(segments).encode("utf-8")
            calls.append(document(job.chat_id, "sokhan.srt", subtitles, SUBTITLES, job.message_id))
        return calls

    @staticmethod
    def _first(job: Job, status: int | None, text: str) -> dict:
        """The status message edited into ``text``, or a fresh reply when there is none."""
        if status is None:
            return reply(job.chat_id, text, job.message_id)
        return edit(job.chat_id, status, text)
