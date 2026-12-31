"""Update handling and Bot API calls of the Space bot, without Telegram."""

import json
import sys
from pathlib import Path

import httpx
import pytest

SPACE_DIR = Path(__file__).resolve().parents[1]
for path in (SPACE_DIR, SPACE_DIR.parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import telegram_bot  # noqa: E402


def _message(chat_type="private", **fields):
    return {"message": {"message_id": 7, "chat": {"id": 42, "type": chat_type}, **fields}}


class _Api:
    def __init__(self, fail_download=False):
        self.sent = []
        self.fail_download = fail_download

    def download(self, file_id, target):
        if self.fail_download:
            raise telegram_bot.BotApiError("getFile: file is too big")
        target.write_bytes(b"audio")

    def send(self, call):
        self.sent.append(call)


def _bot(transcribe=lambda path: "سلام دنیا", api=None, max_seconds=300):
    return telegram_bot.Bot(api or _Api(), transcribe, max_seconds)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"voice": {"file_id": "v", "duration": 4, "file_size": 9000}}, ("v", 4, 9000)),
        ({"audio": {"file_id": "a", "duration": 61}}, ("a", 61, None)),
        ({"video_note": {"file_id": "n", "duration": 9}}, ("n", 9, None)),
        ({"document": {"file_id": "d", "mime_type": "audio/mpeg", "file_size": 5}}, ("d", None, 5)),
    ],
)
def test_the_audio_of_a_message_is_found(fields, expected):
    media = telegram_bot.find_media(fields)
    assert (media.file_id, media.seconds, media.size) == expected


def test_a_document_that_is_not_audio_or_video_is_not_media():
    assert (
        telegram_bot.find_media({"document": {"file_id": "d", "mime_type": "application/pdf"}})
        is None
    )
    assert telegram_bot.find_media({"text": "سلام"}) is None


def test_start_answers_with_the_welcome_text_in_the_webhook_response():
    answer = _bot().handle(_message(text="/start"))
    assert answer["method"] == "sendMessage"
    assert answer["chat_id"] == 42
    assert "۵ دقیقه" in answer["text"]


def test_groups_are_ignored():
    assert _bot().handle(_message(chat_type="group", text="/start")) is None
    assert _bot().handle({"edited_message": {}}) is None


def test_files_over_the_limits_are_refused_before_downloading():
    bot = _bot()
    long_voice = bot.handle(_message(voice={"file_id": "v", "duration": 301}))
    big_file = bot.handle(_message(audio={"file_id": "a", "file_size": 21 * 1024 * 1024}))
    assert long_voice["text"] == telegram_bot.too_long(300)
    assert big_file["text"] == telegram_bot.TOO_BIG
    assert bot.handle(_message(text="hello"))["text"] == telegram_bot.UNSUPPORTED


def test_one_file_per_chat_waits_in_the_queue():
    bot = _bot()
    first = bot.handle(_message(voice={"file_id": "v", "duration": 5}))
    second = bot.handle(_message(voice={"file_id": "w", "duration": 5}))
    assert first["text"] == telegram_bot.RECEIVED
    assert first["reply_parameters"]["message_id"] == 7
    assert second["text"] == telegram_bot.STILL_WORKING


def test_a_full_queue_says_so():
    bot = telegram_bot.Bot(_Api(), lambda path: "", 300, queue_size=1)
    bot.handle(
        {
            "message": {
                "message_id": 1,
                "chat": {"id": 1, "type": "private"},
                "voice": {"file_id": "a"},
            }
        }
    )
    answer = bot.handle(
        {
            "message": {
                "message_id": 2,
                "chat": {"id": 2, "type": "private"},
                "voice": {"file_id": "b"},
            }
        }
    )
    assert answer["text"] == telegram_bot.BUSY


def test_a_long_transcript_is_split_and_only_the_first_part_replies():
    text = ("کلمه " * 1500).strip()
    calls = _bot(transcribe=lambda path: text).answer(42, 7, telegram_bot.Media("v", 5, None))
    assert len(calls) == 2
    assert "reply_parameters" in calls[0] and "reply_parameters" not in calls[1]
    assert " ".join(call["text"] for call in calls).split() == text.split()


@pytest.mark.parametrize(
    ("transcribe", "api", "expected"),
    [
        (lambda path: "", None, telegram_bot.EMPTY),
        (
            lambda path: (_ for _ in ()).throw(telegram_bot.Refused(telegram_bot.QUOTA)),
            None,
            telegram_bot.QUOTA,
        ),
        (lambda path: "متن", _Api(fail_download=True), telegram_bot.FAILED),
    ],
)
def test_every_outcome_gets_an_answer(transcribe, api, expected):
    calls = _bot(transcribe=transcribe, api=api).answer(42, 7, telegram_bot.Media("v", 5, None))
    assert [call["text"] for call in calls] == [expected]


def test_the_downloaded_file_is_gone_after_the_answer():
    seen = []

    def transcribe(path):
        seen.append(path)
        assert path.read_bytes() == b"audio"
        return "سلام"

    _bot(transcribe=transcribe).answer(42, 7, telegram_bot.Media("v", 5, None))
    assert seen and not seen[0].exists()


def test_the_webhook_secret_follows_the_token():
    first = telegram_bot.webhook_secret("123:abc")
    assert first == telegram_bot.webhook_secret("123:abc")
    assert first != telegram_bot.webhook_secret("123:abd")
    assert len(first) == 64


def _api(handler):
    return telegram_bot.BotApi("123:abc", httpx.Client(transport=httpx.MockTransport(handler)))


def test_bot_api_calls_and_downloads(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "voice/1.oga"}})
        if request.url.path.startswith("/file/"):
            return httpx.Response(200, content=b"OggS")
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 8}})

    api = _api(handler)
    api.send(telegram_bot.reply(42, "سلام", 7))
    api.download("v", tmp_path / "audio")

    assert json.loads(requests[0].content) == {
        "chat_id": 42,
        "text": "سلام",
        "reply_parameters": {"message_id": 7, "allow_sending_without_reply": True},
    }
    assert requests[-1].url.path == "/file/bot123:abc/voice/1.oga"
    assert (tmp_path / "audio").read_bytes() == b"OggS"


def test_bot_api_errors_name_the_method_not_the_url():
    api = _api(
        lambda request: httpx.Response(400, json={"ok": False, "description": "Bad Request"})
    )
    with pytest.raises(telegram_bot.BotApiError) as error:
        api.call("sendMessage", chat_id=1, text="x")
    assert str(error.value) == "sendMessage: Bad Request"
    assert "123:abc" not in str(error.value)
