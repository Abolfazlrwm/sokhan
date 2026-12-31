"""The Telegram side of the Space: webhook updates in, transcripts out.

Telegram posts every update to the Space. Quick answers (the welcome text,
refusals, "received") go back in the webhook response itself; a file is
queued for one worker thread, which downloads it to a temporary directory,
transcribes it, replies and deletes it. Nothing is kept: no database, no
account, no copy of the audio or the text.

Hugging Face does not let Spaces connect to api.telegram.org, so on the
Space the worker's Bot API calls go to a relay that forwards them
(deploy/telegram_relay.py); `api_root` names it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import queue
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from sokhan_bot.split import split_message
from sokhan_bot.texts import fa_digits

logger = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
# A request is sent again after a dropped connection or a gateway error from
# the relay, never after Telegram's own refusal. A message whose answer was
# lost may then arrive twice, which is better than a transcript that never
# arrives.
ATTEMPTS = 3
GATEWAY_ERRORS = frozenset({502, 503, 504})
# The Bot API lets a bot download files up to 20 MB.
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024

WELCOME = (
    "سلام! یک پیام صوتی یا فایل صوتی تا {minutes} دقیقه بفرست تا متنش را برایت بنویسم.\n\n"
    "صدا و متن جایی ذخیره نمی‌شوند. این ربات با موتور پیش‌فرض سخن روی سهمیهٔ رایگان GPU "
    "در Hugging Face کار می‌کند؛ اگر سهمیهٔ روزانه تمام شود، چند ساعت بعد دوباره امتحان کن.\n\n"
    "کد و نتایج سنجش: https://github.com/Abolfazlrwm/sokhan"
)
RECEIVED = "دریافت شد؛ در حال تبدیل…"
TOO_LONG = "این فایل بیشتر از {minutes} دقیقه است؛ فایل کوتاه‌تری بفرست."
TOO_BIG = "حجم این فایل بیشتر از ۲۰ مگابایت است و تلگرام اجازهٔ دریافتش را به ربات نمی‌دهد."
UNSUPPORTED = "فقط پیام صوتی، فایل صوتی یا ویدیو را می‌توانم به متن تبدیل کنم."
STILL_WORKING = "هنوز فایل قبلی‌ات در حال تبدیل است؛ وقتی متنش رسید، فایل بعدی را بفرست."
BUSY = "الان چند فایل در صف است؛ چند دقیقهٔ دیگر دوباره بفرست."
EMPTY = "در این صدا گفتاری پیدا نشد."
QUOTA = "سهمیهٔ رایگان GPU برای امروز تمام شده است؛ چند ساعت دیگر دوباره امتحان کن."
FAILED = "تبدیل این فایل انجام نشد؛ دوباره امتحان کن."


def too_long(max_seconds: int) -> str:
    return TOO_LONG.format(minutes=fa_digits(max_seconds // 60))


def webhook_secret(bot_token: str) -> str:
    """The secret Telegram sends with each update, derived from the bot token.

    The Space and the deploy job compute it on their own, so there is no
    second secret to keep in step with the first.
    """
    return hmac.new(bot_token.encode("utf-8"), b"sokhan-webhook", hashlib.sha256).hexdigest()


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


class BotApi:
    """The Bot API methods the worker needs. Errors never carry a URL, which holds the token."""

    def __init__(
        self,
        token: str,
        http: httpx.Client | None = None,
        api_root: str = API_ROOT,
        retry_delay_seconds: float = 2.0,
    ) -> None:
        self._base = f"{api_root}/bot{token}"
        self._files = f"{api_root}/file/bot{token}"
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

    def call(self, method: str, **params: object) -> Any:
        response = self._send("POST", f"{self._base}/{method}", json=params)
        try:
            body = response.json()
        except ValueError:
            raise BotApiError(f"{method}: HTTP {response.status_code}, not JSON") from None
        if not body.get("ok"):
            reason = body.get("description") or f"HTTP {response.status_code}"
            raise BotApiError(f"{method}: {reason}")
        return body["result"]

    def send(self, call: dict) -> None:
        params = dict(call)
        self.call(params.pop("method"), **params)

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
        transcribe: Callable[[Path], str],
        max_seconds: int,
        queue_size: int = 20,
    ) -> None:
        self.api = api
        self.max_seconds = max_seconds
        self._transcribe = transcribe
        self._queue: queue.Queue[tuple[int, int, Media]] = queue.Queue(maxsize=queue_size)
        self._pending: set[int] = set()
        self._lock = threading.Lock()

    def start(self) -> None:
        threading.Thread(target=self._work, name="transcriber", daemon=True).start()

    def handle(self, update: dict) -> dict | None:
        """The webhook answer to an update: a Bot API call, or None to stay silent.

        Only private chats are served, so the bot never answers in a group.
        """
        message = update.get("message")
        if not message or message.get("chat", {}).get("type") != "private":
            return None
        chat_id = message["chat"]["id"]
        message_id = message["message_id"]
        if (message.get("text") or "").startswith(("/start", "/help")):
            return reply(chat_id, WELCOME.format(minutes=fa_digits(self.max_seconds // 60)))
        media = find_media(message)
        if media is None:
            return reply(chat_id, UNSUPPORTED)
        refusal = refusal_for(media, self.max_seconds)
        if refusal:
            return reply(chat_id, refusal, message_id)
        with self._lock:
            if chat_id in self._pending:
                return reply(chat_id, STILL_WORKING, message_id)
            try:
                self._queue.put_nowait((chat_id, message_id, media))
            except queue.Full:
                return reply(chat_id, BUSY, message_id)
            self._pending.add(chat_id)
        return reply(chat_id, RECEIVED, message_id)

    def _work(self) -> None:
        while True:
            chat_id, message_id, media = self._queue.get()
            try:
                for call in self.answer(chat_id, message_id, media):
                    self.api.send(call)
            except Exception:
                logger.exception("could not answer a queued file")
            finally:
                with self._lock:
                    self._pending.discard(chat_id)

    def answer(self, chat_id: int, message_id: int, media: Media) -> list[dict]:
        """The messages that answer one file: its transcript in parts, or why there is none."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio"
            try:
                self.api.download(media.file_id, path)
                text = self._transcribe(path)
            except Refused as refused:
                return [reply(chat_id, refused.text, message_id)]
            except Exception:
                logger.exception("transcription failed")
                return [reply(chat_id, FAILED, message_id)]
        parts = split_message(text) or [EMPTY]
        return [
            reply(chat_id, part, message_id if index == 0 else None)
            for index, part in enumerate(parts)
        ]
