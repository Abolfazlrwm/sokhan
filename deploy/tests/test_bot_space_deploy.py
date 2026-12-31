"""The bot Space deploy: the relay's rules, retried Telegram calls, the final check."""

import io
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest

DEPLOY_DIR = Path(__file__).resolve().parents[1]
if str(DEPLOY_DIR) not in sys.path:
    sys.path.insert(0, str(DEPLOY_DIR))

import sync_bot_space  # noqa: E402
import telegram_relay  # noqa: E402


def _matches(source, path):
    """A Vercel source pattern as a regular expression: `:name(pattern)` is a group."""
    return re.fullmatch(re.sub(r":(\w+)\(", r"(?P<\1>", source), path) is not None


def test_the_relay_forwards_one_bot_and_nothing_else():
    config = telegram_relay.relay_config("123")
    calls, files = config["rewrites"]

    assert _matches(calls["source"], "/bot123:AAE-x_9/sendMessage")
    assert _matches(files["source"], "/file/bot123:AAE-x_9/voice/file_7.oga")
    assert calls["destination"] == "https://api.telegram.org/:call"
    assert files["destination"] == "https://api.telegram.org/file/:path"
    for path in (
        "/bot1234:AAE/sendMessage",
        "/bot12:AAE/sendMessage",
        "/bot123:AAE/sendMessage/more",
        "/file/bot999:AAE/voice/file_7.oga",
        "/",
    ):
        assert not _matches(calls["source"], path)
        assert not _matches(files["source"], path)


def test_the_relay_caches_nothing():
    (rule,) = telegram_relay.relay_config("123")["headers"]
    assert _matches(rule["source"], "/file/bot123:AAE/voice/file_7.oga")
    assert {"key": "x-vercel-enable-rewrite-caching", "value": "0"} in rule["headers"]


def test_the_bot_id_comes_from_the_token():
    assert telegram_relay.bot_id("123456:AAE-x_9") == "123456"
    for token in ("123456", "abc:def", "۱۲۳:AAE", "123:AAE/getMe"):
        with pytest.raises(SystemExit):
            telegram_relay.bot_id(token)


class _Answer:
    def __init__(self, body):
        self._payload = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._payload


def _urlopen(answers, requests):
    def urlopen(request, timeout):
        requests.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return urlopen


def test_a_telegram_call_is_sent_again_after_a_reset_connection(monkeypatch):
    requests = []
    answers = [
        urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer")),
        _Answer({"ok": True, "result": True}),
    ]
    monkeypatch.setattr(sync_bot_space.urllib.request, "urlopen", _urlopen(answers, requests))

    assert sync_bot_space.telegram("1:a", "setWebhook", retry_delay_seconds=0, url="https://x")
    assert len(requests) == 2


def test_a_telegram_refusal_stops_the_deploy_with_its_reason(monkeypatch):
    requests = []
    refusal = urllib.error.HTTPError(
        "https://api.telegram.org",
        400,
        "Bad Request",
        None,
        io.BytesIO(b'{"ok": false, "description": "Bad Request: bad webhook"}'),
    )
    monkeypatch.setattr(sync_bot_space.urllib.request, "urlopen", _urlopen([refusal], requests))

    with pytest.raises(SystemExit, match="bad webhook"):
        sync_bot_space.telegram("1:a", "setWebhook", retry_delay_seconds=0, url="https://x")
    assert len(requests) == 1


class _Page(_Answer):
    def __init__(self, html):
        self._payload = html.encode("utf-8")


def test_the_deploy_waits_for_the_bot_link_on_the_space_page(monkeypatch):
    pages = [
        _Page("<p>ربات هنوز وصل نشده است.</p>"),
        _Page('<p><a href="https://t.me/sokhan_repo_bot">@sokhan_repo_bot</a></p>'),
    ]
    monkeypatch.setattr(sync_bot_space.urllib.request, "urlopen", _urlopen(pages, []))

    sync_bot_space.check_bot_link(timeout_seconds=60, poll_seconds=0)
    assert not pages


def test_a_space_that_never_reaches_the_bot_api_fails_the_deploy(monkeypatch):
    pages = [_Page("<p>ربات هنوز وصل نشده است.</p>")]
    monkeypatch.setattr(sync_bot_space.urllib.request, "urlopen", _urlopen(pages, []))

    with pytest.raises(SystemExit, match="VERCEL_TOKEN"):
        sync_bot_space.check_bot_link(timeout_seconds=0, poll_seconds=0)
