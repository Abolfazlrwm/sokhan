"""The bot Space deploy: retried Telegram calls and the check that the Space reaches the Bot API."""

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

DEPLOY_DIR = Path(__file__).resolve().parents[1]
if str(DEPLOY_DIR) not in sys.path:
    sys.path.insert(0, str(DEPLOY_DIR))

import sync_bot_space  # noqa: E402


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

    with pytest.raises(SystemExit, match="has not reached the Bot API"):
        sync_bot_space.check_bot_link(timeout_seconds=0, poll_seconds=0)
