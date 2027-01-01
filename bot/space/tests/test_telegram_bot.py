"""Update handling and Bot API calls of the Space bot, without Telegram."""

import hashlib
import json
import sys
import time
from pathlib import Path

import httpx
import pytest

SPACE_DIR = Path(__file__).resolve().parents[1]
for path in (SPACE_DIR, SPACE_DIR.parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import reading  # noqa: E402
import telegram_bot  # noqa: E402
from reading import Line  # noqa: E402

VOICE = {"file_id": "v", "duration": 5}


def _message(chat_type="private", message_id=7, chat_id=42, update_id=None, **fields):
    update = {
        "message": {"message_id": message_id, "chat": {"id": chat_id, "type": chat_type}, **fields}
    }
    if update_id is not None:
        update["update_id"] = update_id
    return update


def _said(*texts, seconds=5.0):
    """A transcribe stand-in: one segment per text, spread over ``seconds``."""
    step = seconds / len(texts)
    found = [
        Line(start=index * step, end=(index + 1) * step, text=text, raw_text=text)
        for index, text in enumerate(texts)
    ]
    return lambda path: found


class _Api:
    def __init__(self, fail_download=False, fail_edit=False, fail_status=False):
        self.sent = []
        self.fail_download = fail_download
        self.fail_edit = fail_edit
        self.fail_status = fail_status

    def download(self, file_id, target):
        if self.fail_download:
            raise telegram_bot.BotApiError("getFile: file is too big")
        target.write_bytes(b"audio")

    def send(self, call):
        self.sent.append(call)
        if self.fail_edit and call["method"] == "editMessageText":
            raise telegram_bot.BotApiError("editMessageText: message to edit not found")
        if self.fail_status and len(self.sent) == 1:
            raise telegram_bot.BotApiError("sendMessage: Too Many Requests")
        return {"message_id": 99}


def _bot(transcribe=None, api=None, max_seconds=300, username="sokhan_repo_bot", queue_size=20):
    return telegram_bot.Bot(
        api or _Api(),
        transcribe or _said("سلام دنیا"),
        max_seconds,
        queue_size=queue_size,
        username=username,
    )


def _job(seconds=5):
    return telegram_bot.Job(42, 7, telegram_bot.Media("v", seconds, None))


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/start", "start"),
        ("/Text", "text"),
        ("/text@Sokhan_Repo_Bot please", "text"),
        ("/text@another_bot", None),
        ("hello /text", None),
        ("", None),
    ],
)
def test_the_command_of_a_message(text, expected):
    assert telegram_bot.command_of(text, "sokhan_repo_bot") == expected


def test_an_addressed_command_waits_until_the_bot_knows_its_name():
    assert telegram_bot.command_of("/text@sokhan_repo_bot", "") is None
    assert telegram_bot.command_of("/text", "") == "text"


def test_start_answers_with_the_welcome_text_in_the_webhook_response():
    answer = _bot().handle(_message(text="/start"))
    assert answer["method"] == "sendMessage"
    assert answer["chat_id"] == 42
    assert "۵ دقیقه" in answer["text"]


def test_a_recording_with_the_worker_free_gets_no_webhook_answer():
    bot = _bot()
    # The worker's status message, not the webhook response, answers it.
    assert bot.handle(_message(voice=VOICE)) is None
    assert bot.handle(_message(message_id=8, voice=VOICE))["text"] == telegram_bot.STILL_WORKING


def test_a_recording_behind_others_is_told_its_place_in_the_queue():
    bot = _bot()
    bot.handle(_message(chat_id=1, voice=VOICE))
    answer = bot.handle(_message(chat_id=2, message_id=9, voice=VOICE))
    assert answer["text"] == telegram_bot.QUEUED.format(ahead="۱")
    assert answer["reply_parameters"]["message_id"] == 9


def test_a_full_queue_says_so():
    bot = _bot(queue_size=1)
    bot.handle(_message(chat_id=1, voice=VOICE))
    assert bot.handle(_message(chat_id=2, voice=VOICE))["text"] == telegram_bot.BUSY


def test_files_over_the_limits_are_refused_before_downloading():
    bot = _bot()
    long_voice = bot.handle(_message(voice={"file_id": "v", "duration": 301}))
    big_file = bot.handle(_message(audio={"file_id": "a", "file_size": 21 * 1024 * 1024}))
    assert long_voice["text"] == telegram_bot.too_long(300)
    assert big_file["text"] == telegram_bot.TOO_BIG
    assert bot.handle(_message(text="hello"))["text"] == telegram_bot.UNSUPPORTED


def test_text_in_reply_to_a_recording_in_a_private_chat_transcribes_it():
    bot = _bot()
    answer = bot.handle(
        _message(text="/text", reply_to_message={"message_id": 3, "voice": VOICE}, message_id=4)
    )
    assert answer is None
    assert bot._queue.popleft() == telegram_bot.Job(42, 3, telegram_bot.Media("v", 5, None))


def test_in_a_group_text_in_reply_to_a_recording_is_queued():
    bot = _bot()
    answer = bot.handle(
        _message(
            chat_type="supergroup",
            message_id=11,
            text="/text@sokhan_repo_bot",
            reply_to_message={"message_id": 10, "voice": VOICE},
        )
    )
    assert answer is None
    assert bot._queue.popleft().message_id == 10


def test_in_a_group_everything_else_is_left_alone_or_explained():
    bot = _bot()
    assert bot.handle(_message(chat_type="group", voice=VOICE)) is None
    assert bot.handle(_message(chat_type="group", text="سلام")) is None
    assert bot.handle(_message(chat_type="group", text="/text@another_bot")) is None
    how = bot.handle(_message(chat_type="group", text="/help", message_id=12))
    assert how["text"] == telegram_bot.GROUP_HOW
    assert how["reply_parameters"]["message_id"] == 12
    not_audio = bot.handle(
        _message(chat_type="group", text="/text", reply_to_message={"message_id": 3, "text": "x"})
    )
    assert not_audio["text"] == telegram_bot.GROUP_HOW
    assert not bot._queue


def test_channels_and_edits_are_ignored():
    bot = _bot()
    assert bot.handle(_message(chat_type="channel", voice=VOICE)) is None
    assert bot.handle({"edited_message": {}}) is None


def test_an_update_sent_again_is_handled_once():
    bot = _bot()
    assert bot.handle(_message(update_id=500, text="/start")) is not None
    assert bot.handle(_message(update_id=500, text="/start")) is None


def test_the_status_message_becomes_the_transcript():
    api = _Api()
    _bot(api=api)._answer(_job())
    status, transcript = api.sent
    assert status["method"] == "sendMessage"
    assert status["text"] == "در حال تبدیل ۵ ثانیه صدا به متن…"
    assert status["reply_parameters"]["message_id"] == 7
    assert "inline_keyboard" in transcript.pop("reply_markup")
    assert transcript == telegram_bot.edit(42, 99, "سلام دنیا")


def test_a_status_message_that_cannot_be_edited_is_replaced_by_a_reply():
    api = _Api(fail_edit=True)
    _bot(api=api)._answer(_job())
    assert [call["method"] for call in api.sent] == [
        "sendMessage",
        "editMessageText",
        "sendMessage",
    ]
    assert "inline_keyboard" in api.sent[-1].pop("reply_markup")
    assert api.sent[-1] == telegram_bot.reply(42, "سلام دنیا", 7)


def test_without_a_status_message_the_transcript_is_a_reply():
    api = _Api(fail_status=True)
    _bot(api=api)._answer(_job())
    assert "inline_keyboard" in api.sent[-1].pop("reply_markup")
    assert api.sent[-1] == telegram_bot.reply(42, "سلام دنیا", 7)


def test_the_worker_answers_queued_files_and_frees_the_chat():
    api = _Api()
    bot = _bot(api=api)
    bot.handle(_message(voice=VOICE))
    bot.start()
    deadline = time.monotonic() + 5
    while len(api.sent) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert api.sent[-1]["text"] == "سلام دنیا"
    while bot._pending and time.monotonic() < deadline:
        time.sleep(0.01)
    assert bot.handle(_message(message_id=8, voice=VOICE)) is None


def _answer(bot, job, status=None):
    return bot._calls(job, status, bot._decode([job])[0])


def test_a_long_transcript_is_split_and_every_part_replies_to_the_recording():
    words = ("کلمه " * 1500).strip()
    calls = _answer(_bot(transcribe=_said(words)), _job(), status=99)
    assert [call["method"] for call in calls] == ["editMessageText", "sendMessage"]
    assert calls[1]["reply_parameters"]["message_id"] == 7
    assert " ".join(call["text"] for call in calls).split() == words.split()


def test_a_minute_of_audio_also_gets_srt_subtitles():
    calls = _answer(_bot(transcribe=_said("سلام", "خداحافظ", seconds=61)), _job(61))
    subtitles = calls[-1]
    assert subtitles["method"] == "sendDocument"
    assert subtitles["caption"] == telegram_bot.SUBTITLES
    assert subtitles["reply_parameters"]["message_id"] == 7
    name, content = subtitles["document"]
    assert name == "sokhan.srt"
    assert content.decode("utf-8").startswith("1\n00:00:00,000 --> 00:00:30,500\nسلام\n")


def test_the_length_of_a_file_without_one_comes_from_its_segments():
    bot = _bot(transcribe=_said("سلام", seconds=75))
    without_length = telegram_bot.Job(42, 7, telegram_bot.Media("d", None, None))
    assert _answer(bot, without_length)[-1]["method"] == "sendDocument"


@pytest.mark.parametrize(
    ("transcribe", "seconds"),
    [(_said("سلام", seconds=59), 59), (lambda path: [], 120)],
)
def test_short_or_empty_transcripts_get_no_subtitles(transcribe, seconds):
    calls = _answer(_bot(transcribe=transcribe), _job(seconds))
    assert [call["method"] for call in calls] == ["sendMessage"]


def _refuse(text):
    def transcribe(path):
        raise telegram_bot.Refused(text)

    return transcribe


@pytest.mark.parametrize(
    ("transcribe", "api", "expected"),
    [
        (lambda path: [], None, telegram_bot.EMPTY),
        (_refuse(telegram_bot.QUOTA), None, telegram_bot.QUOTA),
        (_said("متن"), _Api(fail_download=True), telegram_bot.FAILED),
    ],
)
def test_every_outcome_gets_an_answer(transcribe, api, expected):
    calls = _answer(_bot(transcribe=transcribe, api=api), _job(), status=99)
    assert calls == [telegram_bot.edit(42, 99, expected)]


def test_the_downloaded_file_is_gone_after_the_answer():
    seen = []

    def transcribe(path):
        seen.append(path)
        assert path.read_bytes() == b"audio"
        return []

    _answer(_bot(transcribe=transcribe), _job())
    assert seen and not seen[0].exists()


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(42, "۴۲ ثانیه"), (180, "۳ دقیقه"), (185, "۳ دقیقه و ۵ ثانیه")],
)
def test_durations_are_written_in_persian(seconds, expected):
    assert telegram_bot.duration_text(seconds) == expected


def test_a_recording_of_unknown_length_is_still_announced():
    assert telegram_bot.working(None) == "در حال تبدیل صدا به متن…"


@pytest.mark.parametrize(
    ("message", "left"),
    [
        ("You have exceeded your free GPU quota (17 s requested vs. 9 s left).", 9),
        ("You have exceeded your GPU quota (60s requested vs. 40s left). Try again in 0:12:34", 40),
        ("ZeroGPU worker error", None),
    ],
)
def test_the_quota_left_is_read_from_the_refusal(message, left):
    assert telegram_bot.quota_left(message) == left


def test_what_is_left_of_the_quota_is_offered_when_it_is_worth_it():
    shorter = telegram_bot.QUOTA_SHORTER
    assert telegram_bot.quota_message(287) == shorter.format(length="۴ دقیقه و ۴۷ ثانیه")
    assert telegram_bot.quota_message(120) == shorter.format(length="۲ دقیقه")
    assert telegram_bot.quota_message(telegram_bot.MIN_SECONDS_THAT_FIT - 1) == telegram_bot.QUOTA
    assert telegram_bot.quota_message(0) == telegram_bot.QUOTA


def test_the_texts_telegram_shows_fit_its_limits():
    assert len(telegram_bot.DESCRIPTION) <= 512
    assert len(telegram_bot.SHORT_DESCRIPTION) <= 120
    for command in telegram_bot.PRIVATE_COMMANDS + telegram_bot.GROUP_COMMANDS:
        assert command["command"].isascii() and command["command"].islower()
        assert 1 <= len(command["description"]) <= 256


def test_the_webhook_secret_follows_the_token():
    first = telegram_bot.webhook_secret("123:abc")
    assert first == telegram_bot.webhook_secret("123:abc")
    assert first != telegram_bot.webhook_secret("123:abd")
    assert len(first) == 64


def _api(handler):
    return telegram_bot.BotApi(
        "123:abc", httpx.Client(transport=httpx.MockTransport(handler)), retry_delay_seconds=0
    )


def _get_file_answer():
    return httpx.Response(200, json={"ok": True, "result": {"file_path": "voice/1.oga"}})


def test_bot_api_calls_and_downloads(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/getFile"):
            return _get_file_answer()
        if request.url.path.startswith("/file/"):
            return httpx.Response(200, content=b"OggS")
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 8}})

    api = _api(handler)
    assert api.send(telegram_bot.reply(42, "سلام", 7)) == {"message_id": 8}
    api.download("v", tmp_path / "audio")

    assert json.loads(requests[0].content) == {
        "chat_id": 42,
        "text": "سلام",
        "reply_parameters": {"message_id": 7, "allow_sending_without_reply": True},
    }
    assert requests[-1].url.path == "/file/bot123:abc/voice/1.oga"
    assert (tmp_path / "audio").read_bytes() == b"OggS"


def test_a_document_is_uploaded_as_multipart_form_data():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 100}})

    call = telegram_bot.document(42, "sokhan.srt", "۱\n".encode(), telegram_bot.SUBTITLES, 7)
    assert _api(handler).send(call) == {"message_id": 100}

    request = requests[0]
    body = request.content.decode("utf-8")
    assert request.url.path == "/bot123:abc/sendDocument"
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert 'filename="sokhan.srt"' in body and "۱\n" in body
    assert '{"message_id": 7, "allow_sending_without_reply": true}' in body


def test_bot_api_errors_name_the_method_not_the_url():
    api = _api(
        lambda request: httpx.Response(400, json={"ok": False, "description": "Bad Request"})
    )
    with pytest.raises(telegram_bot.BotApiError) as error:
        api.call("sendMessage", chat_id=1, text="x")
    assert str(error.value) == "sendMessage: Bad Request"
    assert "123:abc" not in str(error.value)


def test_a_dropped_connection_or_a_gateway_error_is_sent_again():
    answers = iter(
        [
            httpx.ConnectError("Connection reset by peer"),
            httpx.Response(502, text="Bad Gateway"),
            httpx.Response(200, json={"ok": True, "result": {"username": "sokhan_repo_bot"}}),
        ]
    )

    def handler(request):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert _api(handler).call("getMe") == {"username": "sokhan_repo_bot"}


def test_the_bot_api_gives_up_after_the_last_attempt():
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx.ReadError("Connection reset by peer")

    with pytest.raises(httpx.ReadError):
        _api(handler).call("getMe")
    assert len(requests) == telegram_bot.ATTEMPTS


def test_a_refusal_from_telegram_is_not_sent_again():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(telegram_bot.BotApiError, match="getMe: Unauthorized"):
        _api(handler).call("getMe")
    assert len(requests) == 1


def test_an_answer_that_is_not_json_is_a_bot_api_error():
    api = _api(lambda request: httpx.Response(404, text="The page could not be found"))
    with pytest.raises(telegram_bot.BotApiError) as error:
        api.call("getMe")
    assert str(error.value) == "getMe: HTTP 404, not JSON"


class _CutOff(httpx.SyncByteStream):
    def __iter__(self):
        yield b"Og"
        raise httpx.ReadError("Connection reset by peer")


def test_a_download_cut_off_midway_starts_over(tmp_path):
    downloads = []

    def handler(request):
        if request.url.path.endswith("/getFile"):
            return _get_file_answer()
        downloads.append(request)
        if len(downloads) == 1:
            return httpx.Response(200, stream=_CutOff())
        return httpx.Response(200, content=b"OggS")

    _api(handler).download("v", tmp_path / "audio")
    assert len(downloads) == 2
    assert (tmp_path / "audio").read_bytes() == b"OggS"


def test_two_waiting_short_recordings_share_one_call_in_fifo_order():
    api = _Api()
    seen = []

    def pair(first, second):
        seen.extend([first, second])
        assert first.read_bytes() == second.read_bytes() == b"audio"
        return [[Line(0, 1, "الف", "الف")], [Line(0, 1, "ب", "ب")]]

    bot = telegram_bot.Bot(api, lambda path: pytest.fail("extra call"), 300, pair=pair)
    bot.handle(_message(chat_id=11, voice=VOICE))
    bot.handle(_message(chat_id=12, voice=VOICE))
    bot.handle(_message(chat_id=13, voice={"duration": 61, "file_id": "long"}))
    bot.handle(_message(chat_id=14, voice=VOICE))
    jobs = bot._take()
    assert [job.chat_id for job in jobs] == [11, 12]
    bot._answer(*jobs)
    assert [(call["chat_id"], call["text"]) for call in api.sent[2:]] == [(11, "الف"), (12, "ب")]
    assert len(seen) == 2 and not any(path.exists() for path in seen)
    assert [job.chat_id for job in bot._take()] == [13]
    assert [job.chat_id for job in bot._take()] == [14]


def test_both_results_must_match_before_either_is_sent(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"A")
    second.write_bytes(b"B")
    results = [
        {"sha256": hashlib.sha256(data).hexdigest(), "segments": [index]}
        for index, data in enumerate((b"A", b"B"))
    ]
    assert telegram_bot.checked_pair(first, second, results) == [[0], [1]]
    for broken in (results[:1], results[::-1], results * 2, [results[0], results[0]]):
        with pytest.raises(ValueError):
            telegram_bot.checked_pair(first, second, broken)


def test_one_broken_download_does_not_lose_the_other_recording():
    class Api(_Api):
        def download(self, file_id, target):
            if file_id == "bad":
                raise telegram_bot.BotApiError("unavailable")
            super().download(file_id, target)

    api = Api()
    bot = telegram_bot.Bot(api, _said("سالم"), 300, pair=lambda *paths: pytest.fail("bad pair"))
    bot._answer(_job(), telegram_bot.Job(50, 7, telegram_bot.Media("bad", 9, None)))
    assert [call["text"] for call in api.sent[2:]] == ["سالم", telegram_bot.FAILED]


def test_pair_refusal_links_the_browser_without_another_decode():
    def refused(*paths):
        raise telegram_bot.QuotaRefused(telegram_bot.QUOTA)

    bot = telegram_bot.Bot(_Api(), lambda path: pytest.fail("extra call"), 300, pair=refused)
    bot._answer(_job(), telegram_bot.Job(45, 5, telegram_bot.Media("b", 4, None)))
    for call in bot.api.sent[2:]:
        button = call["reply_markup"]["inline_keyboard"][0][0]
        assert button["url"] == "https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo"
        assert "callback_data" not in button


def _callback(button, chat=42, user=42):
    return {
        "callback_query": {
            "id": "q",
            "data": button["callback_data"],
            "message": {"chat": {"id": chat}},
            "from": {"id": user},
        }
    }


def test_downloads_use_only_the_saved_segments_and_acknowledge_the_callback():
    bot = _bot(transcribe=_said("سلام", "دنیا"))
    bot._answer(_job())
    buttons, _, _, forget = bot.api.sent[-1]["reply_markup"]["inline_keyboard"]
    assert [b["text"] for b in buttons] == ["TXT", "SRT", "WebVTT"]
    for button, suffix, start in zip(
        buttons, ("txt", "srt", "vtt"), ("سلام\nدنیا", "1\n00:00:00,000", "WEBVTT\n"), strict=True
    ):
        assert len(button["callback_data"].encode()) <= 64
        answer = bot.handle(_callback(button))
        assert answer["method"] == "answerCallbackQuery" and answer["callback_query_id"] == "q"
        bot.exports.send_next(bot.api)
        call = bot.api.sent[-1]
        filename, body = call["document"]
        assert filename == f"sokhan.{suffix}" and body.decode().startswith(start)
        assert call["chat_id"] == 42 and call["reply_parameters"]["message_id"] == 7
    assert bot.handle(_callback(forget[0]))["text"] == telegram_bot.REMOVED
    assert bot.handle(_callback(buttons[0]))["text"] == telegram_bot.EXPIRED


def test_only_requester_in_original_group_can_export_or_forget():
    bot = _bot()
    update = _message(
        chat_type="group",
        chat_id=-55,
        text="/text",
        reply_to_message={"message_id": 3, "voice": VOICE},
    )
    update["message"]["from"] = {"id": 33}
    bot.handle(update)
    bot._answer(*bot._take())
    buttons, _, forget = bot.api.sent[-1]["reply_markup"]["inline_keyboard"]
    for button in (buttons[0], forget[0]):
        assert bot.handle(_callback(button, -55, 34))["text"] == telegram_bot.NOT_OWNER
        assert bot.handle(_callback(button, -56, 33))["text"] == telegram_bot.EXPIRED
    assert bot.exports._outbox.empty()
    bot.handle(_callback(buttons[0], -55, 33))
    bot.handle(_callback(forget[0], -55, 33))
    bot.exports.send_next(bot.api)
    assert len(bot.api.sent) == 2


def test_exports_expire_without_another_message(monkeypatch):
    monkeypatch.setattr(telegram_bot, "EXPORT_TTL", 0.05)
    bot = _bot()
    bot._answer(_job())
    button = bot.api.sent[-1]["reply_markup"]["inline_keyboard"][0][0]
    deadline = time.monotonic() + 3
    while bot.exports._items and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not bot.exports._items
    assert bot.handle(_callback(button))["text"] == telegram_bot.EXPIRED


def test_pending_exports_are_bounded_and_eviction_invalidates_buttons(monkeypatch):
    monkeypatch.setattr(telegram_bot, "MAX_EXPORTS", 1)
    bot = _bot()
    old = _answer(bot, _job())[0]["reply_markup"]["inline_keyboard"][0][0]
    bot.handle(_callback(old))
    bot.handle(_callback(old))
    assert bot.exports._outbox.qsize() == 1
    _answer(bot, _job())
    assert bot.handle(_callback(old))["text"] == telegram_bot.EXPIRED
    bot.exports.send_next(bot.api)
    assert not bot.api.sent


def test_a_pair_that_cannot_fit_is_tried_one_recording_at_a_time():
    def single(path):
        return [Line(0, 1, path.name, path.name)]

    bot = telegram_bot.Bot(_Api(), single, 300, pair=lambda first, second: None)
    bot._answer(_job(), telegram_bot.Job(45, 5, telegram_bot.Media("b", 4, None)))
    assert [call["text"] for call in bot.api.sent[2:]] == ["audio-0", "audio-1"]


def test_views_reuse_the_same_decode_and_expire_together():
    calls = []

    def transcribe(path):
        calls.append(path)
        return [
            Line(0, 1, "ساعت ۱۲: ۳۰.", "ساعت 12:30", 0.95),
            Line(65, 66, "می‌روم.", "میروم", 0.75, True),
        ]

    bot = _bot(transcribe=transcribe)
    bot._answer(_job())
    first = bot.api.sent[-1]
    assert first["text"] == "ساعت ۱۲: ۳۰. می‌روم."
    _, views, review, _, forget = first["reply_markup"]["inline_keyboard"]
    assert review[0]["text"] == "بازشنوی ۱ بخش"
    for button, expected in zip(
        views + review,
        (
            "ساعت 12:30 میروم",
            "ساعت ۱۲:۳۰.\n\nمی‌روم.",
            "[۰۰:۰۰] ساعت ۱۲: ۳۰.\n[۰۱:۰۵] می‌روم.",
            "[۰۱:۰۵] می‌روم.",
        ),
        strict=True,
    ):
        assert bot.handle(_callback(button, user=99))["text"] == telegram_bot.NOT_OWNER
        answer = bot.handle(_callback(button))
        assert answer["method"] == "answerCallbackQuery"
        bot.exports.send_next(bot.api)
        message = bot.api.sent[-1]
        assert message["method"] == "sendMessage" and expected in message["text"]
    assert "ساعت" not in message["text"]
    assert len(calls) == 1
    bot.handle(_callback(forget[0]))
    assert bot.handle(_callback(review[0]))["text"] == telegram_bot.EXPIRED


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("۱۴۰۳ / ۱ / ۹ ساعت ۸: ۰۵: ۱۰", "۱۴۰۳/۱/۹ ساعت ۸:۰۵:۱۰"),
        ("۱۲,۰۰۰ و ۲.۵ %", "۱۲٬۰۰۰ و ۲٫۵٪"),
        ("نسخهٔ ۱.۲.۳ و ۱۰.۰.۰.۱", "نسخهٔ ۱.۲.۳ و ۱۰.۰.۰.۱"),
        ("۲۵: ۶۱ یا ۰۲ / ۰۳ / ۰۴", "۲۵: ۶۱ یا ۰۲ / ۰۳ / ۰۴"),
        ("ده و نیم", "ده و نیم"),
    ],
)
def test_reading_keeps_digits_and_does_not_guess_dates(source, expected):
    assert reading.for_reading(source) == expected
    assert reading.for_reading(expected) == expected


def test_paragraphs_and_long_views_preserve_every_word():
    lines = [Line(i, i + 1, "واژه " * 200, "واژه " * 200) for i in range(6)]
    assert len(reading.paragraphs(lines).split("\n\n")) == 2
    bot = _bot(transcribe=lambda path: lines)
    keyboard = _answer(bot, _job())[0]["reply_markup"]["inline_keyboard"]
    bot.handle(_callback(keyboard[1][0]))
    bot.exports.send_next(bot.api)
    assert all(len(call["text"]) <= 4096 for call in bot.api.sent)
    assert sum(call["text"].count("واژه") for call in bot.api.sent) == 1200


def test_cancel_frees_the_slot_and_old_buttons_do_not_cancel_a_new_request():
    bot = _bot(queue_size=3)
    bot.handle(_message(chat_id=1, voice=VOICE))
    queued = bot.handle(_message(chat_id=2, voice=VOICE))
    place, cancel = queued["reply_markup"]["inline_keyboard"][0]
    third = bot.handle(_message(chat_id=3, voice=VOICE))
    status = third["reply_markup"]["inline_keyboard"][0][0]
    assert "۲" in bot.handle(_callback(status, 3, 3))["text"]
    assert bot.handle(_callback(cancel, 2, 4))["text"] == telegram_bot.NOT_OWNER
    assert "۱" in bot.handle(_callback(place, 2, 2))["text"]
    assert "لغو شد" in bot.handle(_callback(cancel, 2, 2))["text"]
    assert "۱" in bot.handle(_callback(status, 3, 3))["text"]
    bot.handle(_message(chat_id=2, voice=VOICE))
    assert "دیگر در صف نیست" in bot.handle(_callback(cancel, 2, 2))["text"]
    assert [job.chat_id for job in bot._queue] == [1, 3, 2]


def test_group_cancellation_is_bound_to_the_requester_and_stops_at_pair_claim():
    bot = telegram_bot.Bot(_Api(), _said("سلام"), 300, pair=lambda a, b: None)
    bot.handle(_message(chat_id=1, voice=VOICE))
    group = _message(
        chat_type="group",
        chat_id=-5,
        text="/text",
        reply_to_message={"message_id": 3, "voice": VOICE},
    )
    group["message"]["from"] = {"id": 42}
    cancel = bot.handle(group)["reply_markup"]["inline_keyboard"][0][1]
    assert bot.handle(_callback(cancel, -5, 45))["text"] == telegram_bot.NOT_OWNER
    assert len(bot._take()) == 2
    assert "شروع شده" in bot.handle(_callback(cancel, -5, 42))["text"]
    assert -5 in bot._pending


def _press(bot, button):
    bot.handle(_callback(button))
    bot.exports.send_next(bot.api)
    return bot.api.sent[-1]


def _correct(bot, text, prompt=99, user=42):
    update = _message(text=text, reply_to_message={"message_id": prompt})
    update["message"]["from"] = {"id": user}
    return bot.handle(update)


def test_private_corrections_update_exports_without_changing_raw_text_or_timing():
    lines = [Line(0, 1, "اول", "اول"), Line(2, 4, "غلط", "خام", 0.3, True)]
    bot = _bot(transcribe=lambda path: lines)
    bot._answer(_job())
    formats, views, review, editor, forget = bot.api.sent[-1]["reply_markup"]["inline_keyboard"]
    menu = _press(bot, editor[0])["reply_markup"]["inline_keyboard"]
    assert "۰۰:۰۲" in menu[1][0]["text"]
    prompt = _press(bot, menu[1][0])
    assert prompt["reply_markup"]["force_reply"] and "غلط" in prompt["text"]
    assert _correct(bot, "اشتباه", user=88)["text"] == telegram_bot.NOT_OWNER
    assert "آخرین پیام" in _correct(bot, "اشتباه", prompt=10)["text"]
    assert "۱۰۰۰" in _correct(bot, "ت" * 1001)["text"]
    assert "۱۰۰۰" in _correct(bot, "  ")["text"]
    item = next(iter(bot.exports._items.values()))
    expires = item.expires
    response = _correct(bot, "  متن\nدرست  ")
    undo = response["reply_markup"]["inline_keyboard"][0][0]
    assert item.expires == expires and item.segments[1].confidence is None
    assert "آخرین پیام" in _correct(bot, "تکرار")["text"]
    assert "پیشنهاد نشده" in bot.handle(_callback(review[0]))["text"]
    assert "اول خام" in _press(bot, views[0])["text"]
    for button in formats:
        name, data = _press(bot, button)["document"]
        result = data.decode()
        assert "متن درست" in result and "غلط" not in result and "اول" in result
        if name != "sokhan.txt":
            assert "00:00:02" in result and "00:00:04" in result
    assert "برگردانده شد" in bot.handle(_callback(undo))["text"]
    assert item.segments == tuple(lines)
    assert "غلط" in _press(bot, review[0])["text"]
    bot.handle(_callback(forget[0]))
    assert bot.handle(_callback(undo))["text"] == telegram_bot.EXPIRED


def test_edit_pages_and_stale_undo_cannot_overwrite_a_newer_change():
    bot = _bot(transcribe=_said(*(str(i) for i in range(7))))
    bot._answer(_job())
    editor = bot.api.sent[-1]["reply_markup"]["inline_keyboard"][-2][0]
    menu = _press(bot, editor)["reply_markup"]["inline_keyboard"]
    last = _press(bot, menu[-1][0])["reply_markup"]["inline_keyboard"]
    assert last[-1][0]["text"] == "قبلی"
    _press(bot, last[0][0])
    undo = _correct(bot, "هفت")["reply_markup"]["inline_keyboard"][0][0]
    _press(bot, menu[0][0])
    _correct(bot, "یک")
    assert "دیگر قابل" in bot.handle(_callback(undo))["text"]
    item = next(iter(bot.exports._items.values()))
    assert item.segments[0].text == "یک" and item.segments[-1].text == "هفت"


def test_group_export_has_no_edit_action_even_with_a_private_button_prefix():
    bot = _bot()
    job = telegram_bot.Job(-8, 9, telegram_bot.Media("v", 3, None), 42)
    keyboard = bot.exports.keyboard(job, _said("سلام")(None))["inline_keyboard"]
    key = keyboard[0][0]["callback_data"].split(":")[1]
    for action in ("page0", "line0", "undo1"):
        button = {"callback_data": f"{action}:{key}"}
        assert bot.handle(_callback(button, -8, 42))["text"] == telegram_bot.EXPIRED
    assert bot.exports._outbox.empty()
