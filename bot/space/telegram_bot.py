"""The Telegram side of the Space: webhook updates in, transcripts out.

Telegram posts every update to the Space. Quick answers (the welcome text,
refusals, a place in the queue) go back in the webhook response itself; a
file is queued for one worker thread. The worker posts a status message,
downloads the file to a temporary directory, transcribes it and edits the
status into the transcript, with SRT subtitles for a recording of a minute
or more; then the file is deleted. In a group the bot answers only /text
sent in reply to a voice message, an audio file or a video. Nothing is
kept: no database, no account, no copy of the audio or the text.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import queue
import re
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from sokhan.core.formats import to_srt
from sokhan_bot.split import split_message
from sokhan_bot.texts import fa_digits

if TYPE_CHECKING:
    # The deploy job imports this module without numpy and the engine's settings.
    from sokhan.core.transcribe import Segment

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
# Telegram sends an update again when the Space answered it late; the ids of
# the last ones handled are kept so that a file is not transcribed twice.
SEEN_UPDATES = 500
# What is left of the GPU quota is offered only for a recording at least this long.
MIN_SECONDS_THAT_FIT = 5

WELCOME = (
    "سلام! پیام صوتی، فایل صوتی یا ویدیوی تا {minutes} دقیقه بفرست تا متن فارسی‌اش را "
    "بنویسم. برای صدای یک دقیقه یا بلندتر، زیرنویس SRT با زمان‌بندی هم می‌فرستم.\n\n"
    "در گروه: ربات را به گروه اضافه کن، روی پیام صوتی ریپلای کن و /text بفرست.\n\n"
    "صدا و متن جایی ذخیره نمی‌شوند. این ربات مدل Whisper فارسی سخن را روی سهمیهٔ رایگان "
    "GPU در Hugging Face اجرا می‌کند؛ اگر سهمیه تمام شود، خبر می‌دهد.\n\n"
    "کد و نتایج سنجش: https://github.com/Abolfazlrwm/sokhan"
)
QUEUED = "پیش از تو {ahead} فایل در صف است؛ نوبتت که برسد، متن همین‌جا می‌آید."
WORKING = "در حال تبدیل {length}صدا به متن…"
TOO_LONG = "این فایل بیشتر از {minutes} دقیقه است؛ فایل کوتاه‌تری بفرست."
TOO_BIG = "حجم این فایل بیشتر از ۲۰ مگابایت است و تلگرام اجازهٔ دریافتش را به ربات نمی‌دهد."
UNSUPPORTED = "فقط پیام صوتی، فایل صوتی یا ویدیو را می‌توانم به متن تبدیل کنم."
GROUP_HOW = "روی یک پیام صوتی، فایل صوتی یا ویدیو ریپلای کن و /text بفرست."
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
    "صدا و متن جایی ذخیره نمی‌شوند. کد و نتایج سنجش: https://github.com/Abolfazlrwm/sokhan"
)
SHORT_DESCRIPTION = "تبدیل گفتار فارسی به متن و زیرنویس SRT؛ متن‌باز و بدون ذخیرهٔ صدا"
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


class Bot:
    """Decides on each update and transcribes queued files one at a time."""

    def __init__(
        self,
        api: BotApi,
        transcribe: Callable[[Path], Sequence[Segment]],
        max_seconds: int,
        queue_size: int = 20,
        username: str = "",
    ) -> None:
        self.api = api
        self.max_seconds = max_seconds
        # The bot's own name, from getMe; until it is known, only unaddressed commands count.
        self.username = username
        self._transcribe = transcribe
        self._queue: queue.Queue[Job] = queue.Queue(maxsize=queue_size)
        self._pending: set[int] = set()
        self._busy = False
        self._seen: deque[int] = deque(maxlen=SEEN_UPDATES)
        self._lock = threading.Lock()

    def start(self) -> None:
        threading.Thread(target=self._work, name="transcriber", daemon=True).start()

    def handle(self, update: dict) -> dict | None:
        """The webhook answer to an update: a Bot API call, or None to stay silent."""
        if self._seen_before(update.get("update_id")):
            return None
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
        return self._accept(Job(chat_id, source["message_id"], media), message["message_id"])

    def _accept(self, job: Job, request_id: int) -> dict | None:
        refusal = refusal_for(job.media, self.max_seconds)
        if refusal:
            return reply(job.chat_id, refusal, request_id)
        with self._lock:
            if job.chat_id in self._pending:
                return reply(job.chat_id, STILL_WORKING, request_id)
            ahead = self._queue.qsize() + (1 if self._busy else 0)
            try:
                self._queue.put_nowait(job)
            except queue.Full:
                return reply(job.chat_id, BUSY, request_id)
            self._pending.add(job.chat_id)
        if ahead:
            return reply(job.chat_id, QUEUED.format(ahead=fa_digits(ahead)), job.message_id)
        # The worker is free: its status message is the answer.
        return None

    def _work(self) -> None:
        while True:
            job = self._queue.get()
            with self._lock:
                self._busy = True
            try:
                self._answer(job)
            except Exception:
                logger.exception("could not answer a queued file")
            finally:
                with self._lock:
                    self._busy = False
                    self._pending.discard(job.chat_id)

    def _answer(self, job: Job) -> None:
        status = self._post_status(job)
        for call in self.answer(job, status):
            try:
                self.api.send(call)
            except BotApiError:
                if call["method"] != "editMessageText":
                    raise
                # The status message was deleted or cannot change: reply afresh.
                self.api.send(reply(job.chat_id, call["text"], job.message_id))

    def _post_status(self, job: Job) -> int | None:
        """The message that says the file is being transcribed and later becomes its text."""
        call = reply(job.chat_id, working(job.media.seconds), job.message_id)
        try:
            return self.api.send(call)["message_id"]
        except Exception:
            logger.warning("could not post the status message", exc_info=True)
            return None

    def answer(self, job: Job, status: int | None = None) -> list[dict]:
        """The calls that answer one file: its transcript in parts with subtitles, or why not."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio"
            try:
                self.api.download(job.media.file_id, path)
                segments = list(self._transcribe(path))
            except Refused as refused:
                return [self._first(job, status, refused.text)]
            except Exception:
                logger.exception("transcription failed")
                return [self._first(job, status, FAILED)]
        text = " ".join(segment.text for segment in segments).strip()
        parts = split_message(text) or [EMPTY]
        calls = [self._first(job, status, parts[0])]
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
