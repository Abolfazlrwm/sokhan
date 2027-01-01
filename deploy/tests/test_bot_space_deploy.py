"""The bot Space deploy: the endpoint check, retried Telegram calls, the bot's menus and the
check that the Space reaches the Bot API."""

import hashlib
import io
import json
import sys
import types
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


def _gradio_client_answering(monkeypatch, answer):
    module = types.ModuleType("gradio_client")

    class Client:
        def __init__(self, space_id, token, verbose):
            pass

        def predict(self, first, second, api_name):
            assert api_name == "/pair"
            return json.dumps(
                [
                    {
                        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                        "segments": [
                            {
                                "start": 0,
                                "end": 1,
                                "text": text,
                                "raw_text": text,
                                "confidence": 0.8,
                                "review": True,
                            }
                        ],
                    }
                    for path, text in zip((first, second), answer, strict=True)
                ]
            )

    module.Client = Client
    module.handle_file = str
    monkeypatch.setitem(sys.modules, "gradio_client", module)


def test_the_endpoint_check_reads_both_recordings(monkeypatch, capsys):
    _gradio_client_answering(monkeypatch, ["بسیار خوب", "بابام برام"])
    sync_bot_space.check_transcription("hf_x", attempts=1)
    assert capsys.readouterr().out.count("pair check:") == 2


@pytest.mark.parametrize("outputs", [["بسیار خوب", "hello"], ["بابام برام", "بسیار خوب"]])
def test_an_unrelated_or_swapped_transcript_fails_the_deploy(monkeypatch, outputs):
    _gradio_client_answering(monkeypatch, outputs)
    with pytest.raises(SystemExit, match="no Persian text|does not match"):
        sync_bot_space.check_transcription("hf_x", attempts=1)


def _telegram_answering(calls, can_join_groups=True):
    def telegram(token, method, **params):
        calls.append((method, params))
        if method == "getMe":
            return {"username": "sokhan_repo_bot", "can_join_groups": can_join_groups}
        if method == "getWebhookInfo":
            return {"url": "https://abol0pati-sokhan-bot.hf.space/telegram"}
        return True

    return telegram


def test_the_webhook_comes_with_menus_and_descriptions(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(sync_bot_space, "telegram", _telegram_answering(calls))

    sync_bot_space.register_webhook("1:a")

    assert [method for method, _ in calls] == [
        "setWebhook",
        "setMyCommands",
        "setMyCommands",
        "setMyDescription",
        "setMyShortDescription",
        "getMe",
        "getWebhookInfo",
    ]
    assert calls[0][1]["allowed_updates"] == ["message", "callback_query"]
    private_menu, group_menu = calls[1][1], calls[2][1]
    assert "scope" not in private_menu
    assert group_menu["scope"] == {"type": "all_group_chats"}
    assert [command["command"] for command in group_menu["commands"]] == ["text", "help"]
    assert "::warning" not in capsys.readouterr().out


def test_a_bot_that_cannot_join_groups_is_a_warning(monkeypatch, capsys):
    monkeypatch.setattr(sync_bot_space, "telegram", _telegram_answering([], can_join_groups=False))

    sync_bot_space.register_webhook("1:a")
    assert "::warning title=Bot Space::the bot cannot be added to groups" in (
        capsys.readouterr().out
    )
