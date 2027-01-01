"""Sokhan's Telegram bot and transcription endpoints on a Hugging Face ZeroGPU Space.

The product's engine (the pinned default weights, beam 5, VAD and the
language-drift retry) decodes on a ZeroGPU slot; cutting the file into
windows, merging and post-processing run on the Space's CPU as in the API
(transcription.py). Public routes:

- POST /telegram, Telegram's webhook (telegram_bot.py);
- the queued endpoint /transcribe, the transcript as one text;
- the queued endpoint /segments, the same transcript as a JSON list of
  timed segments. The bot calls the Space through its public address with
  the owner's token, so ZeroGPU counts the bot's GPU time against that
  account like any other signed-in caller's;
- /lines, the bot view with raw text and review flags;
- /pair, two short recordings in one allocation, with separate results;
- /fixture and /voice_test, fixed public recordings only.

Secrets: TELEGRAM_BOT_TOKEN (without it /telegram answers 404) and HF_TOKEN.
The bot benchmark compares this GPU path with CPU int8 on the same recordings.
"""

import spaces  # noqa: F401, I001  (before anything that touches CUDA)
import torch  # loads the CUDA 12 cuBLAS that CTranslate2 uses on the GPU

import hmac
import json
import logging
import os
import threading
import time
from dataclasses import asdict
from pathlib import Path

import gradio as gr
from fastapi import Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from faster_whisper.utils import download_model
from gradio import Server
from gradio.data_classes import FileData
from sokhan.core.transcribe import (
    DEFAULT_ENGINE,
    PINNED_MODEL_REVISIONS,
    FasterWhisperTranscriber,
)

import bot_fixture
import telegram_bot
import transcription
from reading import Line

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs every request URL at INFO, and a Bot API URL carries the token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

SPACE_ID = os.environ.get("SPACE_ID", "Abol0pati/sokhan-bot")
MAX_SECONDS = 300
TOO_LONG_MESSAGE = f"The audio is longer than the limit of {MAX_SECONDS} seconds."

GPU_COMPUTE = "int8_float16"
MODEL_PATH = download_model(DEFAULT_ENGINE, revision=PINNED_MODEL_REVISIONS[DEFAULT_ENGINE])
_engine = None


def _requested_seconds(windows, language):
    return transcription.gpu_seconds(windows)


def _decode(windows, language, requested):
    global _engine
    started = time.monotonic()
    loading = _engine is None
    if loading:
        _engine = FasterWhisperTranscriber(
            model_size=MODEL_PATH, device="cuda", compute_type=GPU_COMPUTE
        )
    decoded = [
        _engine.transcribe(window, transcription.SAMPLE_RATE, language) for window in windows
    ]
    logger.info(
        "decoded %.1f s of audio in %.1f s%s; %d GPU seconds were requested",
        sum(len(window) for window in windows) / transcription.SAMPLE_RATE,
        time.monotonic() - started,
        " including the engine load" if loading else "",
        requested,
    )
    return decoded


@spaces.GPU(duration=_requested_seconds)
def decode(windows, language):
    return _decode(windows, language, transcription.gpu_seconds(windows))


# The normal estimate is for one recording, not 37 separate VAD and decoder starts.
FIXTURE_GPU_SECONDS = 90


@spaces.GPU(duration=FIXTURE_GPU_SECONDS)
def decode_fixture(windows, language):
    return _decode(windows, language, FIXTURE_GPU_SECONDS), torch.cuda.get_device_name()


app = Server()


def _path(audio: FileData) -> Path:
    return Path(audio["path"] if isinstance(audio, dict) else audio.path)


def _segments(audio: FileData) -> list[Line]:
    try:
        return transcription.segments(_path(audio), decode, MAX_SECONDS)
    except transcription.TooLong as error:
        raise gr.Error(TOO_LONG_MESSAGE) from error


@app.api(name="transcribe")
def transcribe(audio: FileData) -> str:
    """The Persian transcript of an audio or video file of up to five minutes."""
    return " ".join(segment.text for segment in _segments(audio)).strip()


def _timed(found: list[Line]) -> list[dict]:
    return [
        {"start": round(segment.start, 3), "end": round(segment.end, 3), "text": segment.text}
        for segment in found
    ]


@app.api(name="segments")
def segments(audio: FileData) -> str:
    """The same transcript as a JSON list of {"start", "end", "text"}, times in seconds."""
    return json.dumps(_timed(_segments(audio)), ensure_ascii=False)


@app.api(name="lines")
def lines(audio: FileData) -> str:
    """Timed text before and after polish, with the engine score and review flag."""
    return json.dumps([asdict(line) for line in _segments(audio)], ensure_ascii=False)


@app.api(name="pair")
def pair(first: FileData, second: FileData) -> str:
    """Two recordings of up to one minute each, timed independently."""
    paths = [_path(first), _path(second)]
    try:
        results = transcription.pair(*paths, decode, telegram_bot.PAIR_SECONDS)
    except transcription.TooLong as error:
        raise gr.Error("A paired recording exceeds the short-file limit.") from error
    return json.dumps(
        [
            {
                "sha256": telegram_bot.audio_digest(path),
                "segments": [asdict(line) for line in found],
            }
            for path, found in zip(paths, results, strict=True)
        ],
        ensure_ascii=False,
    )


def _fixture(fingerprint: str, *, voice: bool) -> str:
    root = Path(__file__).parent
    result = bot_fixture.measure(
        root / "clips", fingerprint, decode_fixture, GPU_COMPUTE, voice=voice
    )
    result["source"] = (root / "source.txt").read_text(encoding="ascii")
    result["requested_gpu_seconds"] = FIXTURE_GPU_SECONDS
    return json.dumps(result, ensure_ascii=False)


@app.api(name="fixture")
def fixture(fingerprint: str) -> str:
    """Decode only the bundled Common Voice recordings, never caller-supplied audio."""
    return _fixture(fingerprint, voice=False)


@app.api(name="voice_test")
def voice_test(fingerprint: str) -> str:
    """Compare the public clips with three controlled Ogg Opus variants."""
    return _fixture(fingerprint, voice=True)


_client = None


def _predict(endpoint: str, *paths: Path):
    from gradio_client import Client, handle_file
    from gradio_client.exceptions import AppError

    global _client
    if _client is None:
        _client = Client(SPACE_ID, token=os.environ.get("HF_TOKEN"), verbose=False)
    try:
        inputs = [handle_file(str(path)) for path in paths]
        return json.loads(_client.predict(*inputs, api_name=endpoint))
    except AppError as error:
        message = str(error)
        if "quota" in message.lower():
            left = telegram_bot.quota_left(message)
            if len(paths) == 2 and left is not None and left >= transcription.GPU_LOAD_SECONDS:
                # Rejected before inference. A single request may still fit.
                return None
            fits = transcription.audio_seconds_within(left) if left is not None else 0
            raise telegram_bot.QuotaRefused(telegram_bot.quota_message(fits)) from error
        if TOO_LONG_MESSAGE in message:
            raise telegram_bot.Refused(telegram_bot.too_long(MAX_SECONDS)) from error
        raise


def transcribe_for_bot(path: Path) -> list[Line]:
    return [Line(**item) for item in _predict("/lines", path)]


def transcribe_pair(first: Path, second: Path):
    results = _predict("/pair", first, second)
    if results is None:
        return None
    ordered = telegram_bot.checked_pair(first, second, results)
    return [[Line(**item) for item in found] for found in ordered]


BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
bot = None


def find_bot_username(bot: telegram_bot.Bot) -> None:
    """Learn the bot's name, asking every minute until Telegram answers.

    The bot needs it for commands addressed to it in groups (/text@name).
    The page links it, which also shows that the Space reaches the Bot API;
    the deploy job checks for the link.
    """
    while True:
        try:
            bot.username = bot.api.call("getMe")["username"]
            return
        except telegram_bot.BotApiError as error:
            logger.error("Telegram refused getMe (%s); the page shows no bot link", error)
            return
        except Exception as error:
            logger.warning("getMe failed (%r); asking again in a minute", error)
            time.sleep(60)


if BOT_TOKEN:
    bot = telegram_bot.Bot(
        telegram_bot.BotApi(BOT_TOKEN), transcribe_for_bot, MAX_SECONDS, pair=transcribe_pair
    )
    bot.start()
    threading.Thread(target=find_bot_username, args=(bot,), daemon=True).start()
SECRET = telegram_bot.webhook_secret(BOT_TOKEN) if BOT_TOKEN else ""


@app.post("/telegram")
async def telegram(request: Request, x_telegram_bot_api_secret_token: str = Header(default="")):
    if bot is None:
        return Response(status_code=404)
    if not hmac.compare_digest(x_telegram_bot_api_secret_token, SECRET):
        return Response(status_code=403)
    answer = bot.handle(await request.json())
    return JSONResponse(answer) if answer else Response(status_code=200)


PAGE = (Path(__file__).with_name("index.html")).read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    username = bot.username if bot else ""
    link = (
        f'<a href="https://t.me/{username}">@{username}</a>'
        if username
        else "ربات هنوز وصل نشده است."
    )
    return PAGE.replace("{bot_link}", link)


app.launch(show_error=True)
