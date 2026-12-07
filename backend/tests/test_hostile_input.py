"""Malformed or hostile input must be answered with a 4xx, never a 500.

Each case here used to crash a request handler: header and cookie values are
decoded as Latin-1, and ``secrets.compare_digest`` raises a TypeError for
``str`` arguments with non-ASCII characters, so one byte above 0x7F in a
secret-carrying header turned an authentication failure into a server error.
"""

import pytest
from fastapi.testclient import TestClient
from sokhan.auth import secrets_equal
from sokhan.core.webhooks import signature_headers, verify_signature

NON_ASCII = b"s\xe9cr\xe8t"


def test_secrets_equal_compares_any_text_without_raising():
    assert secrets_equal("abc", "abc")
    assert not secrets_equal("abc", "abd")
    assert not secrets_equal("\u00e9t\u00e9", "abc")
    assert not secrets_equal("\ud800", "abc")  # lone surrogate
    assert secrets_equal("\u0633\u062e\u0646", "\u0633\u062e\u0646")


def test_non_ascii_csrf_header_is_forbidden(client):
    registered = client.post(
        "/auth/register", json={"email": "csrf@example.com", "password": "parool-1234"}
    )
    assert registered.status_code == 200
    # The TestClient keeps the session cookie, so this is a cookie-authenticated write.
    response = client.post("/auth/logout", headers={"X-CSRF-Token": NON_ASCII})
    assert response.status_code == 403


def test_non_ascii_admin_key_is_forbidden(app_factory):
    app = app_factory(ADMIN_API_KEY="admin-secret-value")
    with TestClient(app) as client:
        response = client.get("/admin/users/a@example.com", headers={"X-Admin-Key": NON_ASCII})
    assert response.status_code == 403


def test_non_ascii_bot_secret_is_forbidden(app_factory):
    app = app_factory(BOT_API_SECRET="bot-secret-value")
    with TestClient(app) as client:
        response = client.post(
            "/auth/telegram", headers={"X-Bot-Secret": NON_ASCII}, json={"telegram_id": 7}
        )
    assert response.status_code == 403


def test_non_ascii_metrics_token_is_unauthorized(app_factory):
    app = app_factory(METRICS_ENABLED="true", METRICS_TOKEN="s3cret")
    with TestClient(app) as client:
        response = client.get("/metrics", headers={"Authorization": b"Bearer " + NON_ASCII})
    assert response.status_code == 401


def test_non_ascii_device_cookie_falls_back_to_the_email_bucket(client):
    credentials = {"email": "device@example.com", "password": "parool-1234"}
    assert client.post("/auth/register", json=credentials).status_code == 200
    client.cookies.clear()
    forged = b"sokhan_device=0123456789abcdef0123456789abcdef." + NON_ASCII
    response = client.post("/auth/login", json=credentials, headers={"Cookie": forged})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "signature",
    ["v1=\u00e9\u00e9\u00e9", "t=1700000000,v1=\u0633\u062e\u0646", "v1=\ud800"],
)
def test_webhook_signature_check_rejects_non_ascii_signatures(signature):
    body = b'{"event": "job.completed"}'
    headers = signature_headers("whsec", body, timestamp=1_700_000_000)
    assert verify_signature(
        "whsec",
        body,
        headers["X-Sokhan-Signature"],
        headers["X-Sokhan-Timestamp"],
        now=1_700_000_000,
    )
    assert not verify_signature("whsec", body, signature, "1700000000", now=1_700_000_000)


LONE_SURROGATE_BODIES = [
    ("/auth/register", b'{"email": "s@example.com", "password": "abc\\ud800defgh"}'),
    ("/auth/register", b'{"email": "s\\udc00@example.com", "password": "parool-1234"}'),
    ("/auth/login", b'{"email": "s@example.com", "password": "abc\\ud800defgh"}'),
    ("/auth/token-login", b'{"api_token": "\\udfff"}'),
]


@pytest.mark.parametrize(("path", "body"), LONE_SURROGATE_BODIES)
def test_unpaired_surrogates_in_json_are_rejected_with_422(client, path, body):
    response = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "surrogate" in response.text


def test_account_deletion_with_unpaired_surrogate_password_is_rejected(client, auth):
    response = client.request(
        "DELETE",
        "/account",
        headers={**auth, "Content-Type": "application/json"},
        content=b'{"confirm": "sara@example.com", "password": "\\ud800"}',
    )
    assert response.status_code == 422
    assert client.get("/quota", headers=auth).status_code == 200  # account untouched


def test_bot_login_with_unpaired_surrogate_username_is_rejected(app_factory):
    app = app_factory(BOT_API_SECRET="bot-secret-value")
    with TestClient(app) as client:
        response = client.post(
            "/auth/telegram",
            headers={"X-Bot-Secret": "bot-secret-value", "Content-Type": "application/json"},
            content=b'{"telegram_id": 7, "username": "\\ud83d"}',
        )
    assert response.status_code == 422


def test_validation_errors_never_echo_the_submitted_values(client):
    response = client.post(
        "/auth/login", json={"email": "s@example.com", "password": ["hunter2-secret"]}
    )
    assert response.status_code == 422
    assert "hunter2-secret" not in response.text
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "password"]
    assert set(error) == {"loc", "msg", "type"}
