"""Sokhan's Telegram bot and transcription endpoint on a Hugging Face ZeroGPU Space.

The product's engine (the pinned default weights, beam 5, VAD and the
language-drift retry) decodes on a ZeroGPU slot; cutting the file into
windows, merging and post-processing run on the Space's CPU as in the API
(transcription.py). Two ways in:

- POST /telegram, Telegram's webhook (telegram_bot.py);
- the queued endpoint /transcribe, for gradio_client and for the bot. The
  bot calls it through the Space's public address with the owner's token,
  so ZeroGPU counts the bot's GPU time against that account like any other
  signed-in caller's.

Secrets: TELEGRAM_BOT_TOKEN (without it /telegram answers 404) and HF_TOKEN.
Variable: TELEGRAM_API_ROOT, the relay for Bot API calls, which Hugging Face
does not let a Space make to api.telegram.org itself.
The published accuracy was measured on CPU with int8 weights; here the same
int8 weights run with float16 compute, which has not been measured.
"""

import spaces  # noqa: F401, I001  (before anything that touches CUDA)
import torch  # noqa: F401  (loads the CUDA 12 cuBLAS that CTranslate2 uses on the GPU)

import hmac
import logging
import os
import threading
import time
from pathlib import Path

import gradio as gr
from fastapi import Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from faster_whisper.utils import download_model
from gradio import Server
from gradio.data_classes import FileData
from sokhan.core.transcribe import DEFAULT_ENGINE, PINNED_MODEL_REVISIONS, FasterWhisperTranscriber

import telegram_bot
import transcription

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs every request URL at INFO, and a Bot API URL carries the token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

SPACE_ID = os.environ.get("SPACE_ID", "Abol0pati/sokhan-bot")
MAX_SECONDS = 300
TOO_LONG_MESSAGE = f"The audio is longer than the limit of {MAX_SECONDS} seconds."

MODEL_PATH = download_model(DEFAULT_ENGINE, revision=PINNED_MODEL_REVISIONS[DEFAULT_ENGINE])
_engine = None


def _requested_seconds(windows, language):
    return transcription.gpu_seconds(windows)


@spaces.GPU(duration=_requested_seconds)
def decode(windows, language):
    """Every window on the GPU; each GPU worker builds the engine once."""
    global _engine
    if _engine is None:
        _engine = FasterWhisperTranscriber(
            model_size=MODEL_PATH, device="cuda", compute_type="int8_float16"
        )
    return [_engine.transcribe(window, transcription.SAMPLE_RATE, language) for window in windows]


app = Server()


@app.api(name="transcribe")
def transcribe(audio: FileData) -> str:
    """The Persian transcript of an audio or video file of up to five minutes."""
    path = audio["path"] if isinstance(audio, dict) else audio.path
    try:
        return transcription.transcribe(path, decode, MAX_SECONDS)
    except transcription.TooLong as error:
        raise gr.Error(TOO_LONG_MESSAGE) from error


_client = None


def transcribe_for_bot(path: Path) -> str:
    from gradio_client import Client, handle_file
    from gradio_client.exceptions import AppError

    global _client
    if _client is None:
        _client = Client(SPACE_ID, token=os.environ.get("HF_TOKEN"), verbose=False)
    try:
        return _client.predict(handle_file(str(path)), api_name="/transcribe")
    except AppError as error:
        if "quota" in str(error).lower():
            raise telegram_bot.Refused(telegram_bot.QUOTA) from error
        if TOO_LONG_MESSAGE in str(error):
            raise telegram_bot.Refused(telegram_bot.too_long(MAX_SECONDS)) from error
        raise


BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_API_ROOT = os.environ.get("TELEGRAM_API_ROOT", "").rstrip("/") or telegram_bot.API_ROOT
bot = None
bot_username = ""


def find_bot_username(api: telegram_bot.BotApi) -> None:
    """Learn the bot's name for the page, asking every minute until Telegram answers.

    The link on the page also shows that the Space reaches the Bot API; the
    deploy job checks for it.
    """
    global bot_username
    while True:
        try:
            bot_username = api.call("getMe")["username"]
            return
        except telegram_bot.BotApiError as error:
            logger.error("Telegram refused getMe (%s); the page shows no bot link", error)
            return
        except Exception as error:
            logger.warning("getMe failed (%r); asking again in a minute", error)
            time.sleep(60)


if BOT_TOKEN:
    bot_api = telegram_bot.BotApi(BOT_TOKEN, api_root=TELEGRAM_API_ROOT)
    bot = telegram_bot.Bot(bot_api, transcribe_for_bot, MAX_SECONDS)
    bot.start()
    threading.Thread(target=find_bot_username, args=(bot_api,), daemon=True).start()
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
    link = (
        f'<a href="https://t.me/{bot_username}">@{bot_username}</a>'
        if bot_username
        else "ربات هنوز وصل نشده است."
    )
    return PAGE.replace("{bot_link}", link)


app.launch(show_error=True)
