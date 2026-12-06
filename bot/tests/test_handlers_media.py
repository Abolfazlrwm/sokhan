"""Media intake and event-loop hygiene in the bot handlers (audit BOT-01..03)."""

import asyncio
import threading
import time
from types import SimpleNamespace

from sokhan_bot import texts
from sokhan_bot.handlers import TELEGRAM_DOWNLOAD_LIMIT_BYTES, Handlers, is_media_document
from sokhan_bot.store import TokenStore

JOB_ID = "3f2a9c4e-1b7d-4e0a-9c55-2d7f1e0b8a61"


class SlowClient:
    """Every backend call blocks its thread for `delay` seconds."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.settings = SimpleNamespace(web_base_url="http://web.test")
        self.uploads: list[str] = []
        self.threads: set[str] = set()

    def _work(self) -> None:
        self.threads.add(threading.current_thread().name)
        time.sleep(self.delay)

    def register_telegram(self, telegram_id, username):
        self._work()
        return "tok"

    def get_quota(self, token):
        self._work()
        return {
            "plan": "free",
            "used_minutes": 0.0,
            "limit_minutes": 30,
            "remaining_minutes": 30.0,
            "max_file_minutes": 10,
        }

    def upload_audio(self, token, filename, content, want_summary=True):
        self._work()
        self.uploads.append(filename)
        return JOB_ID

    def get_job(self, token, job_id):
        self._work()
        return {"id": job_id, "status": "processing", "progress": 40.0}


class FakeMessage:
    def __init__(self, chat_id=7, **media):
        self.chat = SimpleNamespace(id=chat_id)
        self.from_user = SimpleNamespace(id=chat_id, username="nima")
        self.voice = media.get("voice")
        self.audio = media.get("audio")
        self.video = None
        self.video_note = None
        self.document = media.get("document")
        self.answers: list[str] = []

    async def answer(self, text, **_):
        self.answers.append(text)
        return SimpleNamespace(message_id=99)


class FakeBot:
    async def get_file(self, file_id):
        return SimpleNamespace(file_path="voice.ogg")

    async def download_file(self, path, destination):
        destination.write(b"OggS-audio")


def _handlers(tmp_path, client):
    store = TokenStore(str(tmp_path / "store.json"))
    store.set(7, "tok")
    return Handlers(client, store)


def test_backend_calls_do_not_block_the_event_loop(tmp_path):
    """While one chat waits on a slow backend, the loop keeps running."""
    client = SlowClient(delay=0.5)
    handlers = _handlers(tmp_path, client)
    ticks = 0

    async def heartbeat():
        nonlocal ticks
        for _ in range(20):
            await asyncio.sleep(0.02)
            ticks += 1

    async def scenario():
        await asyncio.gather(handlers.quota(FakeMessage()), heartbeat())

    asyncio.run(scenario())
    assert ticks == 20  # a blocking call would have starved the heartbeat
    assert "MainThread" not in client.threads


def test_voice_message_is_uploaded(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    voice = SimpleNamespace(file_id="f", file_unique_id="u", duration=5, file_size=1000)
    message = FakeMessage(voice=voice)
    asyncio.run(handlers.media(message, FakeBot()))
    assert client.uploads == ["voice-u.ogg"]
    assert message.answers[0] == texts.VOICE_RECEIVED


def test_files_over_the_telegram_limit_get_an_explanation(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    audio = SimpleNamespace(
        file_id="f",
        file_unique_id="u",
        file_name="talk.mp3",
        duration=60,
        file_size=TELEGRAM_DOWNLOAD_LIMIT_BYTES + 1,
    )
    message = FakeMessage(audio=audio)
    asyncio.run(handlers.media(message, FakeBot()))
    assert client.uploads == []
    assert "۲۰ مگابایت" in message.answers[0]
    assert "http://web.test/fa/new" in message.answers[0]


def test_non_audio_documents_are_refused_in_persian(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    document = SimpleNamespace(
        file_id="f",
        file_unique_id="u",
        file_name="report.pdf",
        mime_type="application/pdf",
        file_size=1000,
    )
    message = FakeMessage(document=document)
    asyncio.run(handlers.media(message, FakeBot()))
    assert client.uploads == []
    assert message.answers == [texts.UNSUPPORTED_FILE]


def test_audio_documents_are_accepted(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    document = SimpleNamespace(
        file_id="f", file_unique_id="u", file_name="lecture.m4a", mime_type=None, file_size=10
    )
    asyncio.run(handlers.media(FakeMessage(document=document), FakeBot()))
    assert client.uploads == ["lecture.m4a"]


def test_media_document_detection():
    assert is_media_document("audio/ogg", None)
    assert is_media_document("video/mp4", "x.bin")
    assert is_media_document(None, "VOICE.OPUS")
    assert not is_media_document("application/zip", "a.zip")
    assert not is_media_document(None, None)


def test_track_rejects_malformed_job_ids(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    message = FakeMessage()
    asyncio.run(handlers.track(message, SimpleNamespace(args="../../quota")))
    assert message.answers == [texts.INVALID_JOB_ID]


def test_track_reports_progress_for_a_valid_id(tmp_path):
    client = SlowClient()
    handlers = _handlers(tmp_path, client)
    message = FakeMessage()
    asyncio.run(handlers.track(message, SimpleNamespace(args=JOB_ID)))
    assert message.answers and texts.INVALID_JOB_ID not in message.answers
