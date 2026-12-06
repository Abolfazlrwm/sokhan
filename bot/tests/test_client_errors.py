"""Status-code mapping, job-id validation and plan parsing in the backend client.

Restored after the file was emptied by accident in b3b43e3 (audit COR-08).
"""

import httpx
import pytest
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
from sokhan_bot.config import BotSettings


def _client(handler) -> SokhanClient:
    settings = BotSettings(
        telegram_bot_token="t",
        api_base_url="http://api.test",
        web_base_url="http://web.test",
    )
    return SokhanClient(settings, transport=httpx.MockTransport(handler))


def test_upload_402_quota_exceeded():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            402,
            json={"detail": {"code": "quota_exceeded", "used_minutes": 30.0, "limit_minutes": 30}},
        )

    with _client(handler) as client:
        with pytest.raises(QuotaError):
            client.upload_audio("tok", "voice.ogg", b"bytes")


def test_upload_402_file_too_long():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            402,
            json={
                "detail": {
                    "code": "file_too_long",
                    "plan": "free",
                    "file_minutes": 14.2,
                    "max_file_minutes": 10,
                }
            },
        )

    with _client(handler) as client:
        with pytest.raises(FileTooLongError) as excinfo:
            client.upload_audio("tok", "voice.ogg", b"bytes")
    assert excinfo.value.max_file_minutes == 10
    assert excinfo.value.file_minutes == pytest.approx(14.2)


def test_upload_other_failure_is_plain_backend_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "boom"})

    with _client(handler) as client:
        with pytest.raises(BackendError) as excinfo:
            client.upload_audio("tok", "voice.ogg", b"bytes")
    assert not isinstance(excinfo.value, QuotaError)
    assert not isinstance(excinfo.value, FileTooLongError)


def test_get_plans_parses_catalogue():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/plans"
        return httpx.Response(
            200,
            json={
                "plans": [
                    {
                        "code": "free",
                        "title_fa": "رایگان",
                        "title_en": "Free",
                        "max_file_minutes": 10,
                        "monthly_minutes": 30,
                    },
                    {
                        "code": "pro",
                        "title_fa": "حرفه‌ای",
                        "title_en": "Pro",
                        "max_file_minutes": 180,
                        "monthly_minutes": 1200,
                    },
                ]
            },
        )

    with _client(handler) as client:
        plans = client.get_plans()
    assert [plan["code"] for plan in plans] == ["free", "pro"]
    assert plans[1]["max_file_minutes"] == 180


JOB_ID = "3f2a9c4e-1b7d-4e0a-9c55-2d7f1e0b8a61"


@pytest.mark.parametrize(
    "call",
    [
        lambda client: client.upload_audio("tok", "voice.ogg", b"bytes"),
        lambda client: client.get_job("tok", JOB_ID),
        lambda client: client.get_quota("tok"),
    ],
)
def test_revoked_token_raises_auth_error(call):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "invalid token"})

    with _client(handler) as client:
        with pytest.raises(AuthError):
            call(client)


@pytest.mark.parametrize(
    ("status", "error"),
    [(413, UploadTooLargeError), (422, UnsupportedMediaError)],
)
def test_upload_maps_size_and_decode_failures(status, error):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "nope"})

    with _client(handler) as client:
        with pytest.raises(error):
            client.upload_audio("tok", "voice.ogg", b"bytes")


@pytest.mark.parametrize("job_id", ["../quota", "a/b", "x" * 100, "", "jobs?x=1"])
def test_invalid_job_ids_never_reach_the_api(job_id):
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError(f"unexpected request to {request.url}")

    assert not is_job_id(job_id)
    with _client(handler) as client:
        with pytest.raises(BackendError):
            client.get_job("tok", job_id)


def test_valid_job_id_is_requested_verbatim():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"id": JOB_ID, "status": "queued"})

    with _client(handler) as client:
        assert client.get_job("tok", JOB_ID)["status"] == "queued"
    assert seen == [f"/jobs/{JOB_ID}"]
