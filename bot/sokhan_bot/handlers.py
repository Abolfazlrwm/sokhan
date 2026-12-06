"""aiogram message and callback handlers for the Sokhan bot.

Every backend call goes through ``asyncio.to_thread``: the HTTP client is
synchronous (30 s timeout, multi-MB uploads), and calling it directly from
an ``async`` handler froze the whole bot for every chat while one request
was in flight (audit BOT-01).
"""

import asyncio
import io
import logging
import time
from collections.abc import Callable
from pathlib import PurePath
from typing import TypeVar

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

from sokhan_bot import texts
from sokhan_bot.client import (
    AuthError,
    BackendError,
    FileTooLongError,
    QuotaError,
    SokhanClient,
    UnsupportedMediaError,
    UploadTooLargeError,
    is_job_id,
)
from sokhan_bot.notify import progress_message
from sokhan_bot.split import split_message
from sokhan_bot.store import TokenStore

logger = logging.getLogger(__name__)

_RATE_LIMIT_SECONDS = 10.0
# Telegram's Bot API refuses downloads above 20 MB.
TELEGRAM_DOWNLOAD_LIMIT_BYTES = 20 * 1024 * 1024
_AUDIO_SUFFIXES = frozenset(
    {".mp3", ".m4a", ".mp4", ".wav", ".ogg", ".oga", ".opus", ".webm", ".flac", ".aac"}
)


def is_media_document(mime_type: str | None, filename: str | None) -> bool:
    """Whether a Telegram *document* plausibly holds audio or video."""
    if mime_type and mime_type.split("/", 1)[0] in ("audio", "video"):
        return True
    if not filename:
        return False
    return PurePath(filename).suffix.lower() in _AUDIO_SUFFIXES


T = TypeVar("T")


def _job_keyboard(job_id: str, web_base_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=texts.SUMMARY_BUTTON, callback_data=f"summary:{job_id}"),
                InlineKeyboardButton(
                    text=texts.WEB_ARCHIVE_BUTTON,
                    url=f"{web_base_url}/fa/jobs/{job_id}",
                ),
            ]
        ]
    )


class Handlers:
    """Handler group sharing one backend client and token store."""

    def __init__(self, client: SokhanClient, store: TokenStore) -> None:
        self.client = client
        self.store = store
        self._last_job_at: dict[int, float] = {}

        self.router = Router(name="sokhan")
        self.router.message.register(self.start, CommandStart())
        self.router.message.register(self.quota, Command("quota"))
        self.router.message.register(self.upgrade, Command("upgrade"))
        self.router.message.register(self.track, Command("track"))
        self.router.message.register(
            self.media,
            F.voice | F.audio | F.video | F.video_note | F.document,
        )
        self.router.callback_query.register(self.summary, F.data.startswith("summary:"))

    def _rate_limited(self, chat_id: int) -> bool:
        now = time.monotonic()
        if now - self._last_job_at.get(chat_id, 0.0) < _RATE_LIMIT_SECONDS:
            return True
        self._last_job_at[chat_id] = now
        return False

    async def _ensure_token(self, message: Message) -> str | None:
        cached = self.store.get(message.chat.id)
        if cached:
            return cached
        sender = message.from_user
        if sender is None:
            # Channel posts and anonymous admins carry no user to register.
            return None
        try:
            token = await asyncio.to_thread(
                self.client.register_telegram, sender.id, sender.username
            )
        except BackendError:
            logger.exception("telegram register failed")
            await message.answer(texts.SERVER_UNREACHABLE)
            return None
        self.store.set(message.chat.id, token)
        return token

    async def _authed(self, chat_id: int, user: User | None, call: Callable[[str], T]) -> T:
        """Run `call(token)` off the event loop, re-registering once if revoked.

        A web logout or a newer sign-in revokes the token cached for this
        chat; without the retry every later request would fail. Raises
        BackendError when the backend is unreachable or rejects again.
        """
        return await asyncio.to_thread(self._authed_blocking, chat_id, user, call)

    def _authed_blocking(self, chat_id: int, user: User | None, call: Callable[[str], T]) -> T:
        token = self.store.get(chat_id)
        if token:
            try:
                return call(token)
            except AuthError:
                logger.info("token for chat %s was revoked; re-registering", chat_id)
                self.store.forget(chat_id)
        if user is None:
            raise AuthError("no Telegram user to re-register this chat with")
        token = self.client.register_telegram(user.id, user.username)
        self.store.set(chat_id, token)
        return call(token)

    async def start(self, message: Message) -> None:
        token = await self._ensure_token(message)
        if not token:
            return
        # The cached token doubles as the connect code, so make sure it still
        # works before showing it; a backend outage keeps the cached one.
        try:
            await self._authed(message.chat.id, message.from_user, self.client.get_quota)
        except BackendError:
            pass
        token = self.store.get(message.chat.id) or token
        await message.answer(texts.WELCOME.format(connect_code=token))

    async def quota(self, message: Message) -> None:
        token = await self._ensure_token(message)
        if not token:
            return
        try:
            info = await self._authed(message.chat.id, message.from_user, self.client.get_quota)
        except BackendError:
            await message.answer(texts.SERVER_UNREACHABLE)
            return
        await message.answer(
            texts.QUOTA_LINE.format(
                plan=texts.PLAN_LABELS.get(info.get("plan", "free"), info.get("plan", "free")),
                used=round(info["used_minutes"], 1),
                limit=info["limit_minutes"],
                remaining=round(info["remaining_minutes"], 1),
                max_file=info.get("max_file_minutes", 10),
            )
        )

    async def upgrade(self, message: Message) -> None:
        """Render the plan catalogue so users know what a subscription buys."""
        try:
            plans = await asyncio.to_thread(self.client.get_plans)
        except BackendError:
            await message.answer(texts.SERVER_UNREACHABLE)
            return
        lines = [texts.UPGRADE_HEADER]
        for plan in plans:
            lines.append(
                texts.UPGRADE_PLAN_LINE.format(
                    title=texts.PLAN_LABELS.get(plan["code"], plan["code"]),
                    max_file=plan["max_file_minutes"],
                    monthly=plan["monthly_minutes"],
                )
            )
        lines.append("")
        lines.append(texts.UPGRADE_FOOTER)
        await message.answer("\n".join(lines))

    async def track(self, message: Message, command: CommandObject) -> None:
        token = self.store.get(message.chat.id)
        if not token:
            await message.answer(texts.NEED_START)
            return
        job_id = (command.args or "").strip()
        if not job_id:
            await message.answer("شناسهٔ پردازش را بنویس، مثلاً: /track 3f2a…")
            return
        if not is_job_id(job_id):
            await message.answer(texts.INVALID_JOB_ID)
            return
        try:
            job = await self._authed(
                message.chat.id, message.from_user, lambda t: self.client.get_job(t, job_id)
            )
        except BackendError:
            await message.answer(texts.UNKNOWN_JOB)
            return
        await message.answer(progress_message(job))

    async def media(self, message: Message, bot: Bot) -> None:
        if self._rate_limited(message.chat.id):
            await message.answer(texts.RATE_LIMITED)
            return
        token = await self._ensure_token(message)
        if not token:
            return

        media = (
            message.voice
            or message.audio
            or message.video
            or message.video_note
            or message.document
        )
        if media is None:
            return
        filename = getattr(media, "file_name", None) or f"voice-{media.file_unique_id}.ogg"
        if media is message.document and not is_media_document(
            getattr(media, "mime_type", None), getattr(media, "file_name", None)
        ):
            await message.answer(texts.UNSUPPORTED_FILE)
            return
        size = getattr(media, "file_size", None) or 0
        if size > TELEGRAM_DOWNLOAD_LIMIT_BYTES:
            await message.answer(
                texts.FILE_TOO_BIG_FOR_TELEGRAM.format(
                    size_mb=texts.fa_digits(round(size / (1024 * 1024), 1)),
                    web_url=f"{self.client.settings.web_base_url}/fa/new",
                )
            )
            return

        # Pre-flight guard: Telegram reports the duration up front, so a
        # file longer than the plan's per-file cap is refused before any
        # download. If the quota lookup fails, fall through — the backend
        # enforces its own caps on upload anyway.
        duration = getattr(media, "duration", None)
        if duration:
            try:
                quota = await asyncio.to_thread(self.client.get_quota, token)
                max_file = int(quota.get("max_file_minutes", 10))
                if max_file and duration > max_file * 60:
                    await message.answer(
                        texts.FILE_TOO_LONG.format(
                            file_minutes=round(duration / 60.0, 1), max_file=max_file
                        )
                    )
                    return
            except BackendError:
                pass

        try:
            telegram_file = await bot.get_file(media.file_id)
            if not telegram_file.file_path:
                raise RuntimeError("Telegram returned no file path")
            buffer = io.BytesIO()
            await bot.download_file(telegram_file.file_path, destination=buffer)
            content = buffer.getvalue()
        except Exception:
            logger.exception("failed to download media")
            await message.answer(texts.DOWNLOAD_FAILED)
            return

        try:
            job_id = await self._authed(
                message.chat.id,
                message.from_user,
                lambda t: self.client.upload_audio(t, filename, content),
            )
        except FileTooLongError as exc:
            await message.answer(
                texts.FILE_TOO_LONG.format(
                    file_minutes=round(exc.file_minutes, 1), max_file=exc.max_file_minutes
                )
            )
            return
        except QuotaError:
            await message.answer(texts.QUOTA_EXHAUSTED)
            return
        except UnsupportedMediaError:
            await message.answer(texts.CORRUPTED_AUDIO)
            return
        except UploadTooLargeError:
            await message.answer(texts.UPLOAD_TOO_LARGE)
            return
        except BackendError:
            logger.exception("upload failed for chat %s", message.chat.id)
            await message.answer(texts.SERVER_UNREACHABLE)
            return

        await message.answer(texts.VOICE_RECEIVED)
        # The progress message doubles as the job-id notice: the notifier
        # keeps editing it with a live bar until the transcript replaces it.
        progress_note = await message.answer(
            progress_message({"id": job_id, "status": "queued", "progress": 0.0}),
            reply_markup=_job_keyboard(job_id, self.client.settings.web_base_url),
        )
        self.store.track(
            job_id,
            message.chat.id,
            message_id=progress_note.message_id,
            progress=0.0,
            status="queued",
        )

    async def summary(self, callback: CallbackQuery) -> None:
        if callback.message is None or callback.data is None:
            await callback.answer()
            return
        token = self.store.get(callback.message.chat.id)
        if not token:
            await callback.answer(texts.NEED_START, show_alert=True)
            return

        job_id = callback.data.split(":", 1)[1]
        if not is_job_id(job_id):
            await callback.answer(texts.UNKNOWN_JOB, show_alert=True)
            return
        try:
            job = await self._authed(
                callback.message.chat.id,
                callback.from_user,
                lambda t: self.client.get_job(t, job_id),
            )
        except BackendError:
            await callback.answer(texts.UNKNOWN_JOB, show_alert=True)
            return

        if job.get("summary"):
            for chunk in split_message(job["summary"]):
                await callback.message.answer(chunk)
            await callback.answer()
        elif job.get("want_summary"):
            await callback.answer(texts.SUMMARY_NOT_READY, show_alert=True)
        else:
            await callback.answer(texts.SUMMARY_DISABLED, show_alert=True)
