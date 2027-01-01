#!/usr/bin/env python3
"""Publish the Telegram bot Space (bot/space/) and point the bot at it.

Used by .github/workflows/bot-space.yml. The Space runs the product's
engine code, so the upload bundles backend/sokhan and the two shared bot
modules next to the app. In order:

1. create the Space on ZeroGPU hardware if it does not exist;
2. store the Space's HF token and, when set, TELEGRAM_BOT_TOKEN as secrets;
3. upload the bundle (a new commit rebuilds the Space);
4. check two public recordings through /pair in a single allocation;
5. with a bot token, register the Space's /telegram route as the webhook,
   set the bot's command menus and descriptions, and wait until the
   Space's page links the bot, which it does once the Space has reached
   the Bot API.

    HF_TOKEN=... [TELEGRAM_BOT_TOKEN=...] python deploy/sync_bot_space.py

BOT_SPACE_HF_TOKEN, when set, is the token stored in the Space for its
calls to its own endpoint; a read-only token is enough. Otherwise HF_TOKEN
is stored.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bot"), str(ROOT / "bot" / "space")]

from reading import Line  # noqa: E402
from telegram_bot import (  # noqa: E402
    DESCRIPTION,
    GROUP_COMMANDS,
    PRIVATE_COMMANDS,
    SHORT_DESCRIPTION,
    checked_pair,
    webhook_secret,
)

SPACE_ID = "Abol0pati/sokhan-bot"
SPACE_HOST = "https://abol0pati-sokhan-bot.hf.space"
HARDWARE = "zero-a10g"
APP_FILES = (
    "app.py",
    "transcription.py",
    "bot_fixture.py",
    "reading.py",
    "telegram_bot.py",
    "index.html",
    "requirements.txt",
    "README.md",
)
BOT_MODULES = ("__init__.py", "split.py", "texts.py")
FIXTURE_MANIFEST = ROOT / "benchmarks" / "data" / "manifest.csv"
FAILED_STAGES = {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE"}
IDLE_STAGES = {"SLEEPING", "PAUSED", "STOPPED"}
# The runner's connection to Telegram is sometimes reset; every call made
# here can safely be sent again.
TELEGRAM_ATTEMPTS = 3


def annotate(level: str, message: str) -> None:
    """A GitHub Actions annotation: readable from the run page and the checks API."""
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level} title=Bot Space::{escaped}", flush=True)


def build_bundle(target: Path) -> None:
    for name in APP_FILES:
        shutil.copy2(ROOT / "bot" / "space" / name, target / name)
    shutil.copytree(
        ROOT / "backend" / "sokhan",
        target / "sokhan",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    # Only the CC0 recordings go to the Space. References stay on the scoring runner.
    clips = target / "clips"
    clips.mkdir()
    for path in (FIXTURE_MANIFEST.parent / "clips").glob("cv_fa_*.wav"):
        shutil.copy2(path, clips / path.name)
    (target / "source.txt").write_text(os.environ.get("GITHUB_SHA", "local"), encoding="ascii")
    (target / "sokhan_bot").mkdir()
    for name in BOT_MODULES:
        shutil.copy2(ROOT / "bot" / "sokhan_bot" / name, target / "sokhan_bot" / name)


def wait_until_running(api: HfApi, timeout_seconds: int = 1800) -> None:
    deadline = time.monotonic() + timeout_seconds
    stage = None
    while time.monotonic() < deadline:
        stage = api.get_space_runtime(SPACE_ID).stage
        if stage in FAILED_STAGES:
            raise SystemExit(f"the Space stopped at {stage}; see its logs on huggingface.co")
        if stage == "RUNNING":
            return
        if stage in IDLE_STAGES:
            api.restart_space(SPACE_ID)
        time.sleep(20)
    raise SystemExit(f"the Space did not start within {timeout_seconds} s (last stage {stage})")


def check_transcription(token: str, attempts: int = 8) -> None:
    """Check that two distinct voices come back in input order."""
    from gradio_client import Client, handle_file

    rows = FIXTURE_MANIFEST.read_text(encoding="utf-8").splitlines()[1:3]
    clips = [FIXTURE_MANIFEST.parent / row.partition("|")[0] for row in rows]
    for attempt in range(1, attempts + 1):
        try:
            answer = Client(SPACE_ID, token=token, verbose=False).predict(
                *(handle_file(str(clip)) for clip in clips), api_name="/pair"
            )
            break
        except Exception as error:  # the Space may still be restarting
            annotate("warning", f"attempt {attempt}: {type(error).__name__}: {error}")
            if attempt == attempts:
                raise
            time.sleep(45)
    outputs = checked_pair(*clips, json.loads(answer))
    for row, segments in zip(rows, outputs, strict=True):
        reference = row.partition("|")[2]
        lines = [Line(**segment) for segment in segments]
        text = " ".join(line.text for line in lines).strip()
        if any(
            not line.raw_text or line.confidence is None or not isinstance(line.review, bool)
            for line in lines
        ):
            raise SystemExit("incomplete review data")
        if not any("\u0600" <= char <= "\u06ff" for char in text):
            raise SystemExit("the endpoint returned no Persian text")
        if reference.split()[0] not in text:
            raise SystemExit("paired transcript does not match its recording")
        annotate("notice", f"pair check: reference «{reference}», transcript «{text}»")


def telegram(token: str, method: str, retry_delay_seconds: float = 15, **params: object) -> Any:
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(params).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    for attempt in range(1, TELEGRAM_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            if error.code < 500:
                # A refusal: Telegram sends its reason in a JSON body.
                body = json.loads(error.read().decode("utf-8"))
                break
            failure = f"HTTP {error.code}"
        except OSError as error:  # URLError, a reset connection, a timeout
            failure = str(error)
        annotate("warning", f"{method}, attempt {attempt}: {failure}")
        if attempt < TELEGRAM_ATTEMPTS:
            time.sleep(retry_delay_seconds * attempt)
    else:
        raise SystemExit(f"Telegram did not answer {method}: {failure}")
    if not body.get("ok"):
        raise SystemExit(f"Telegram refused {method}: {body.get('description')}")
    return body["result"]


def register_webhook(bot_token: str) -> None:
    telegram(
        bot_token,
        "setWebhook",
        url=f"{SPACE_HOST}/telegram",
        secret_token=webhook_secret(bot_token),
        allowed_updates=["message", "callback_query"],
        max_connections=4,
    )
    telegram(bot_token, "setMyCommands", commands=PRIVATE_COMMANDS)
    telegram(bot_token, "setMyCommands", commands=GROUP_COMMANDS, scope={"type": "all_group_chats"})
    telegram(bot_token, "setMyDescription", description=DESCRIPTION)
    telegram(bot_token, "setMyShortDescription", short_description=SHORT_DESCRIPTION)
    if not telegram(bot_token, "getMe").get("can_join_groups"):
        annotate(
            "warning",
            "the bot cannot be added to groups, where it answers /text; allow it in BotFather "
            "(/mybots, Bot Settings, Allow Groups?)",
        )
    info = telegram(bot_token, "getWebhookInfo")
    annotate(
        "notice",
        f"webhook: {info.get('url')} (pending updates: {info.get('pending_update_count')}, "
        f"last error: {info.get('last_error_message') or 'none'})",
    )


def check_bot_link(timeout_seconds: int = 300, poll_seconds: float = 30) -> None:
    """Wait until the Space's page links the bot: the Space has had an answer to getMe."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            with urllib.request.urlopen(f"{SPACE_HOST}/", timeout=30) as response:
                page = response.read().decode("utf-8")
        except OSError:
            page = ""
        link = re.search(r'href="https://t\.me/(\w+)"', page)
        if link:
            annotate("notice", f"the Space reaches the Bot API: its page links @{link.group(1)}")
            return
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"the Space's page has no bot link after {timeout_seconds} s: the Space has not "
                "reached the Bot API, so the bot cannot fetch files or send transcripts. "
                "Its logs on huggingface.co show why."
            )
        time.sleep(poll_seconds)


def main() -> int:
    token = os.environ.get("HF_TOKEN", "")
    if not token:
        print("HF_TOKEN is not set.", file=sys.stderr)
        return 1
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    api = HfApi(token=token)

    api.create_repo(
        SPACE_ID, repo_type="space", space_sdk="gradio", space_hardware=HARDWARE, exist_ok=True
    )
    if api.get_space_runtime(SPACE_ID).requested_hardware != HARDWARE:
        api.request_space_hardware(SPACE_ID, HARDWARE)
    api.add_space_secret(SPACE_ID, "HF_TOKEN", os.environ.get("BOT_SPACE_HF_TOKEN") or token)
    if bot_token:
        api.add_space_secret(SPACE_ID, "TELEGRAM_BOT_TOKEN", bot_token)
    else:
        print("TELEGRAM_BOT_TOKEN is not set: the Space runs without the bot.")

    sha = os.environ.get("GITHUB_SHA", "")[:7] or "local"
    with tempfile.TemporaryDirectory() as directory:
        build_bundle(Path(directory))
        commit = api.upload_folder(
            folder_path=directory,
            repo_id=SPACE_ID,
            repo_type="space",
            commit_message=f"sync from GitHub {sha}",
            delete_patterns=["*.py", "*.html", "sokhan/**", "sokhan_bot/**", "clips/**"],
        )
    print(f"uploaded: {getattr(commit, 'commit_url', None) or 'no change'}")

    # A new commit or secret restarts the Space; give the build a moment to begin.
    time.sleep(60)
    wait_until_running(api)
    check_transcription(token)
    if bot_token:
        register_webhook(bot_token)
        check_bot_link()
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit as stop:
        if stop.code not in (0, None):
            annotate("error", str(stop.code))
        raise
    except Exception as error:
        annotate("error", f"{type(error).__name__}: {error}")
        raise
    raise SystemExit(code)
