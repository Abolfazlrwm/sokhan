"""Outgoing email: SMTP transport, password reset and address verification."""

from __future__ import annotations

import re
import smtplib
import socketserver
import threading
import time
from email import message_from_bytes, policy
from pathlib import Path

import pytest
import sokhan.db as db
from fastapi.testclient import TestClient
from sokhan.auth import generate_token, hash_password, token_hash
from sokhan.config import get_settings
from sokhan.core import account_tokens, mail
from sokhan.core.mail import MailConfigError, MailError, OutgoingMail
from sokhan.models import User

ACCOUNT = {"email": "mina@example.com", "password": "parool-1234"}
NEW_PASSWORD = "nieuw-wachtwoord-9"
LINK = re.compile(r"(https?://\S+?)#token=([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")


# ---------------------------------------------------------------- helpers


@pytest.fixture()
def mail_app(app_factory, tmp_path):
    """An app that writes its email into DATA_DIR/mail-outbox."""
    return app_factory(MAIL_BACKEND="file", WEB_BASE_URL="https://sokhan.example")


@pytest.fixture()
def mclient(mail_app):
    with TestClient(mail_app) as test_client:
        yield test_client


def outbox() -> list:
    directory = mail.outbox_dir()
    if not directory.exists():
        return []
    return [
        message_from_bytes(path.read_bytes(), policy=policy.default)
        for path in sorted(directory.glob("*.eml"))
    ]


def text_of(message) -> str:
    return message.get_body(preferencelist=("plain",)).get_content()


def link_in(message) -> tuple[str, str]:
    found = LINK.search(text_of(message))
    assert found, text_of(message)
    return found.group(1), found.group(2)


def register(client, **extra):
    response = client.post("/auth/register", json={**ACCOUNT, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def forgot(client, email=ACCOUNT["email"], locale="fa"):
    return client.post("/auth/password/forgot", json={"email": email, "locale": locale})


def reset(client, token, password=NEW_PASSWORD):
    return client.post("/auth/password/reset", json={"token": token, "new_password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ------------------------------------------------------- mail settings


def _settings(**env):
    return get_settings().model_copy(update=env)


def test_auto_transport_follows_smtp_host(app):
    assert mail.mail_transport(_settings()) == "none"
    assert not mail.mail_enabled(_settings())
    assert mail.mail_transport(_settings(smtp_host="smtp.example.com")) == "smtp"
    assert mail.mail_transport(_settings(mail_backend="file")) == "file"
    assert mail.mail_transport(_settings(mail_backend="none", smtp_host="x")) == "none"


@pytest.mark.parametrize(
    "overrides, problem",
    [
        ({"smtp_security": "none", "smtp_username": "u@x.io", "smtp_password": "p"}, "plain"),
        ({"smtp_username": "u@x.io"}, "both"),
        ({"mail_from": "not an address"}, "MAIL_FROM"),
    ],
)
def test_unsafe_or_broken_smtp_settings_are_refused(app, overrides, problem):
    settings = _settings(smtp_host="smtp.example.com", **overrides)
    with pytest.raises(MailConfigError, match=problem):
        mail.check_mail_settings(settings)


def test_required_verification_without_email_stops_the_start(app_factory):
    with pytest.raises(MailConfigError, match="REQUIRE_VERIFIED_EMAIL"):
        app_factory(REQUIRE_VERIFIED_EMAIL="true")


def test_sender_defaults_to_the_smtp_login(app):
    settings = _settings(smtp_host="h", smtp_username="bot@example.com", smtp_password="p")
    assert mail.sender_address(settings) == "Sokhan <bot@example.com>"
    assert (
        mail.sender_address(_settings(mail_from="Team <t@example.org>")) == "Team <t@example.org>"
    )


def test_messages_are_multipart_and_marked_automatic(app):
    message = mail.build_message(
        OutgoingMail(to="a@example.com", subject="سلام", text="متن", html="<p>متن</p>"),
        _settings(mail_from="Sokhan <no-reply@sokhan.example>"),
    )
    assert message.get_content_type() == "multipart/alternative"
    assert message["Auto-Submitted"] == "auto-generated"
    assert message["Message-ID"].endswith("@sokhan.example>")
    assert message["Subject"] == "سلام"


@pytest.mark.parametrize(
    "to, subject",
    [("a@example.com\r\nBcc: victim@example.com", "hi"), ("a@example.com", "hi\r\nBcc: x@y.z")],
)
def test_header_injection_is_impossible(app, to, subject):
    with pytest.raises(ValueError):
        mail.build_message(OutgoingMail(to=to, subject=subject, text="t", html="h"))


# ----------------------------------------------------------- SMTP wire


class _SmtpSink(socketserver.StreamRequestHandler):
    """Just enough of RFC 5321 for smtplib: records what it receives."""

    received: list[bytes] = []

    def _reply(self, line: str) -> None:
        self.wfile.write(f"{line}\r\n".encode())

    def handle(self) -> None:
        self._reply("220 sink ready")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.strip().upper()
            if command.startswith(b"EHLO") or command.startswith(b"HELO"):
                self._reply("250-sink")
                self._reply("250 8BITMIME")
            elif command == b"DATA":
                self._reply("354 go ahead")
                body = b""
                while True:
                    chunk = self.rfile.readline()
                    if chunk in (b".\r\n", b""):
                        break
                    body += chunk
                type(self).received.append(body)
                self._reply("250 queued")
            elif command == b"QUIT":
                self._reply("221 bye")
                return
            else:
                self._reply("250 ok")


@pytest.fixture()
def smtp_sink():
    _SmtpSink.received = []
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SmtpSink)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1], _SmtpSink.received
    server.shutdown()
    server.server_close()


def test_smtp_delivers_over_the_wire(app, smtp_sink):
    port, received = smtp_sink
    settings = _settings(
        smtp_host="127.0.0.1",
        smtp_port=port,
        smtp_security="none",
        mail_from="Sokhan <no-reply@sokhan.example>",
    )
    mail.send_mail(
        OutgoingMail(to="reader@example.com", subject="آزمایش", text="سلام دنیا", html="<p>x</p>"),
        settings,
    )
    assert len(received) == 1
    parsed = message_from_bytes(received[0], policy=policy.default)
    assert parsed["To"] == "reader@example.com"
    assert parsed["Subject"] == "آزمایش"
    assert "سلام دنیا" in text_of(parsed)


def test_an_unreachable_relay_is_a_mail_error_not_a_crash(app):
    settings = _settings(
        smtp_host="127.0.0.1", smtp_port=1, smtp_security="none", smtp_timeout_seconds=2.0
    )
    with pytest.raises(MailError):
        mail.send_mail(OutgoingMail(to="a@example.com", subject="s", text="t", html="h"), settings)


class _RecordingSmtp:
    calls: list[str] = []
    offers_starttls = True

    def __init__(self, host, port, timeout=None, context=None):
        type(self).calls.append(f"connect {host}:{port}")

    def ehlo(self):
        type(self).calls.append("ehlo")

    def starttls(self, context=None):
        if not type(self).offers_starttls:
            raise smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server.")
        assert context is not None and context.check_hostname
        type(self).calls.append("starttls")

    def login(self, user, password):
        type(self).calls.append(f"login {user}")

    def send_message(self, message):
        type(self).calls.append(f"send {message['To']}")

    def quit(self):
        type(self).calls.append("quit")

    def close(self):
        pass


@pytest.fixture()
def recording_smtp(monkeypatch):
    _RecordingSmtp.calls = []
    _RecordingSmtp.offers_starttls = True
    monkeypatch.setattr(mail.smtplib, "SMTP", _RecordingSmtp)
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", _RecordingSmtp)
    return _RecordingSmtp


def _secure_settings(**extra):
    return _settings(
        smtp_host="smtp.example.com",
        smtp_username="bot@example.com",
        smtp_password="s3cret",
        **extra,
    )


def test_starttls_comes_before_the_login(app, recording_smtp):
    mail.send_mail(
        OutgoingMail(to="a@example.com", subject="s", text="t", html="h"), _secure_settings()
    )
    assert recording_smtp.calls == [
        "connect smtp.example.com:587",
        "ehlo",
        "starttls",
        "ehlo",
        "login bot@example.com",
        "send a@example.com",
        "quit",
    ]


def test_no_starttls_means_no_login_and_no_send(app, recording_smtp):
    recording_smtp.offers_starttls = False
    with pytest.raises(MailError, match="STARTTLS"):
        mail.send_mail(
            OutgoingMail(to="a@example.com", subject="s", text="t", html="h"), _secure_settings()
        )
    assert not any(call.startswith(("login", "send")) for call in recording_smtp.calls)


def test_implicit_tls_logs_in_without_starttls(app, recording_smtp):
    mail.send_mail(
        OutgoingMail(to="a@example.com", subject="s", text="t", html="h"),
        _secure_settings(smtp_security="ssl", smtp_port=465),
    )
    assert "starttls" not in recording_smtp.calls
    assert "login bot@example.com" in recording_smtp.calls


def test_failed_delivery_is_logged_without_the_address(app, caplog):
    sent = mail.deliver_quietly(
        OutgoingMail(to="private@example.com", subject="s", text="t", html="h")
    )
    assert sent is False
    assert "to an address at example.com" in caplog.text
    assert "private@" not in caplog.text


# ------------------------------------------------------------ link tokens


def test_tokens_reject_garbage_and_other_purposes():
    key = account_tokens.derive_key(b"k" * 32)
    later = int(time.time()) + 60
    token = account_tokens.issue(key, account_tokens.VERIFY_EMAIL, "user-1", "a@b.c", later)
    now = time.time()
    assert account_tokens.read_claims(token, account_tokens.VERIFY_EMAIL, now).user_id == "user-1"
    assert account_tokens.read_claims(token, account_tokens.PASSWORD_RESET, now) is None
    assert account_tokens.verify(key, token, "a@b.c")
    assert not account_tokens.verify(key, token, "other@b.c")
    assert not account_tokens.verify(account_tokens.derive_key(b"x" * 32), token, "a@b.c")
    for garbage in ["", "abc", "a.b.c", "!!.??", "e30.sig", "x" * 600, token + "x" * 600]:
        assert account_tokens.read_claims(garbage, account_tokens.VERIFY_EMAIL, now) is None
    expired = account_tokens.issue(key, account_tokens.VERIFY_EMAIL, "user-1", "a@b.c", int(now))
    assert account_tokens.read_claims(expired, account_tokens.VERIFY_EMAIL, now) is None


# --------------------------------------------------------- API: status


def test_status_says_whether_the_server_sends_email(client):
    status = client.get("/auth/status").json()
    assert status["email_enabled"] is False
    assert status["email_verification_required"] is False


def test_status_reports_email_when_configured(mclient):
    assert mclient.get("/auth/status").json()["email_enabled"] is True


def test_forgot_password_without_email_is_an_honest_503(client):
    response = forgot(client)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "mail_disabled"


# ---------------------------------------------------- API: verification


def test_sign_up_sends_a_verification_link_that_verifies(mclient):
    register(mclient, locale="en")
    status_before = mclient.get("/auth/status").json()
    assert status_before["email_verified"] is False
    [message] = outbox()
    assert message["To"] == ACCOUNT["email"]
    assert message["Content-Language"] == "en"
    base, token = link_in(message)
    # links point at WEB_BASE_URL, never at the request's Host header
    assert base == "https://sokhan.example/en/verify-email"

    other_browser = TestClient(mclient.app)
    verified = other_browser.post("/auth/email/verify", json={"token": token})
    assert verified.status_code == 200
    assert verified.json() == {"email": ACCOUNT["email"], "email_verified": True}
    assert mclient.get("/auth/status").json()["email_verified"] is True
    assert mclient.get("/auth/session").json()["email_verified"] is True
    # idempotent
    assert other_browser.post("/auth/email/verify", json={"token": token}).status_code == 200


def test_persian_mail_is_rtl_with_persian_digits(mclient):
    register(mclient)
    [message] = outbox()
    assert message["Subject"] == "تأیید نشانی ایمیل در سخن"
    html = message.get_body(preferencelist=("html",)).get_content()
    assert 'dir="rtl"' in html
    assert "۴۸ ساعت" in text_of(message)


def test_a_tampered_verification_link_is_refused(mclient):
    register(mclient)
    _, token = link_in(outbox()[0])
    payload, _, signature = token.partition(".")
    forged = f"{payload}.{signature[:-2]}AA"
    response = mclient.post("/auth/email/verify", json={"token": forged})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_token"
    assert mclient.get("/auth/status").json()["email_verified"] is False


def test_a_verification_link_cannot_reset_the_password(mclient):
    register(mclient)
    _, token = link_in(outbox()[0])
    assert reset(mclient, token).status_code == 400


def test_resend_needs_an_unverified_address_and_is_rate_limited(mclient):
    body = register(mclient)
    headers = {"X-CSRF-Token": body["csrf_token"]}
    # sign-up used 1 of 3 emails this hour
    for _ in range(2):
        assert (
            mclient.post("/auth/email/verify/resend", json={}, headers=headers).status_code == 202
        )
    limited = mclient.post("/auth/email/verify/resend", json={}, headers=headers)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
    assert len(outbox()) == 3

    _, token = link_in(outbox()[-1])
    mclient.post("/auth/email/verify", json={"token": token})
    again = mclient.post("/auth/email/verify/resend", json={}, headers=headers)
    assert again.status_code == 409


def test_resend_is_csrf_protected(mclient):
    register(mclient)
    assert mclient.post("/auth/email/verify/resend", json={}).status_code == 403


# ------------------------------------------------------ API: password reset


def test_reset_flow_end_to_end(mclient):
    old = register(mclient)
    outbox_before = len(outbox())
    mclient.cookies.clear()

    assert forgot(mclient, ACCOUNT["email"].upper()).status_code == 202
    message = outbox()[outbox_before]
    assert message["Subject"] == "بازنشانی رمز عبور سخن"
    base, token = link_in(message)
    assert base == "https://sokhan.example/fa/reset-password"

    response = reset(mclient, token)
    assert response.status_code == 200, response.text
    fresh = response.json()
    assert "sokhan_session" in response.headers["set-cookie"]
    # every other session and API token is signed out
    assert mclient.get("/jobs", headers=bearer(old["api_token"])).status_code == 401
    assert mclient.get("/jobs", headers=bearer(fresh["api_token"])).status_code == 200
    # the link worked once
    assert reset(mclient, token, "nog-een-ander-1").status_code == 400
    # the new password signs in, the old one does not
    mclient.cookies.clear()
    assert mclient.post("/auth/login", json=ACCOUNT).status_code == 401
    login = mclient.post("/auth/login", json={"email": ACCOUNT["email"], "password": NEW_PASSWORD})
    assert login.status_code == 200
    # reading the inbox proved the address
    assert mclient.get("/auth/status").json()["email_verified"] is True
    # and the owner was told about the change
    notice = outbox()[-1]
    assert notice["Subject"] == "رمز عبور حساب سخن تغییر کرد"
    assert link_in_plain(notice).endswith("/fa/forgot-password")


def link_in_plain(message) -> str:
    return re.findall(r"https?://\S+", text_of(message))[-1]


def test_unknown_and_telegram_addresses_get_the_same_answer_and_no_mail(mclient):
    with db.session_scope() as session:
        session.add(
            User(
                email="tg-42@telegram.sokhan.local",
                password_hash=hash_password(generate_token()),
                token_hash=token_hash(generate_token()),
                telegram_id=42,
            )
        )
    for address in ["nobody@example.com", "tg-42@telegram.sokhan.local"]:
        response = forgot(mclient, address)
        assert response.status_code == 202
        assert response.json() == {"status": "accepted"}
    assert outbox() == []


def test_forgot_password_cannot_flood_an_inbox(mclient):
    register(mclient)  # 1 email (verification)
    for _ in range(5):
        assert forgot(mclient).status_code == 202
    assert len(outbox()) == 3


def test_reset_links_expire(app_factory):
    expired_app = app_factory(MAIL_BACKEND="file", PASSWORD_RESET_TTL_MINUTES="0")
    with TestClient(expired_app) as client:
        register(client)
        forgot(client)
        _, token = link_in(outbox()[-1])
        response = reset(client, token)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_token"


def test_a_password_change_kills_outstanding_reset_links(mclient):
    body = register(mclient)
    forgot(mclient)
    _, token = link_in(outbox()[-1])
    changed = mclient.post(
        "/auth/password",
        json={"current_password": ACCOUNT["password"], "new_password": NEW_PASSWORD},
        headers={"X-CSRF-Token": body["csrf_token"]},
    )
    assert changed.status_code == 200
    assert outbox()[-1]["Subject"] == "رمز عبور حساب سخن تغییر کرد"
    assert reset(mclient, token, "nog-een-ander-1").status_code == 400


def test_reset_needs_a_real_password(mclient):
    register(mclient)
    forgot(mclient)
    _, token = link_in(outbox()[-1])
    assert reset(mclient, token, "short").status_code == 422
    # the link survives a rejected attempt
    assert reset(mclient, token).status_code == 200


def test_reset_lifts_a_login_lockout(app_factory):
    locked_app = app_factory(MAIL_BACKEND="file", LOGIN_MAX_FAILURES="2")
    with TestClient(locked_app) as client:
        register(client)
        client.cookies.clear()
        wrong = {"email": ACCOUNT["email"], "password": "wrong-password"}
        for _ in range(2):
            client.post("/auth/login", json=wrong)
        assert client.post("/auth/login", json=wrong).status_code == 429
        forgot(client)
        _, token = link_in(outbox()[-1])
        assert reset(client, token).status_code == 200
        client.cookies.clear()
        fresh = {"email": ACCOUNT["email"], "password": NEW_PASSWORD}
        assert client.post("/auth/login", json=fresh).status_code == 200


# ----------------------------------------------- REQUIRE_VERIFIED_EMAIL


def test_required_verification_holds_uploads_until_confirmed(app_factory, wav_bytes, fake_engine):
    strict = app_factory(MAIL_BACKEND="file", REQUIRE_VERIFIED_EMAIL="true")
    with TestClient(strict) as client:
        body = register(client)
        headers = bearer(body["api_token"])
        client.cookies.clear()
        assert client.get("/auth/status").json()["email_verification_required"] is True
        upload = {"file": ("a.wav", wav_bytes, "audio/wav")}
        refused = client.post("/jobs", files=upload, headers=headers)
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "email_unverified"
        openai = client.post("/v1/audio/transcriptions", files=upload, headers=headers)
        assert openai.status_code == 403

        _, token = link_in(outbox()[-1])
        assert client.post("/auth/email/verify", json={"token": token}).status_code == 200
        assert client.post("/jobs", files=upload, headers=headers).status_code in (200, 201, 202)


def test_telegram_accounts_are_exempt_from_required_verification(
    app_factory, wav_bytes, fake_engine
):
    strict = app_factory(MAIL_BACKEND="file", REQUIRE_VERIFIED_EMAIL="true")
    token = generate_token()
    with db.session_scope() as session:
        session.add(
            User(
                email="tg-7@telegram.sokhan.local",
                password_hash=hash_password(generate_token()),
                token_hash=token_hash(token),
                telegram_id=7,
            )
        )
    with TestClient(strict) as client:
        upload = {"file": ("a.wav", wav_bytes, "audio/wav")}
        response = client.post("/jobs", files=upload, headers=bearer(token))
        assert response.status_code in (200, 201, 202)


def test_outbox_files_are_complete_messages(mclient):
    register(mclient)
    files = list(Path(mail.outbox_dir()).iterdir())
    assert [path.suffix for path in files] == [".eml"]


# ------------------------------------------------------------------ CLI


def test_send_test_email_writes_one_message(app_factory, capsys):
    from sokhan.cli import main

    app_factory(MAIL_BACKEND="file")
    assert main(["send-test-email", "ops@example.com"]) == 0
    [message] = outbox()
    assert message["To"] == "ops@example.com"
    assert "sent a test message" in capsys.readouterr().out


def test_send_test_email_says_when_email_is_off(app, capsys):
    from sokhan.cli import main

    assert main(["send-test-email", "ops@example.com"]) == 1
    assert "disabled" in capsys.readouterr().out


def test_forgot_password_email_check_is_linear_and_strict():
    from sokhan.api.routes_email import _plausible_email

    assert _plausible_email("a@b.co")
    for bad in ["", "a@b", "@b.co", "a@.co", "a@b.", "a b@c.de", "a@b@c.de", "x" * 300 + "@b.co"]:
        assert not _plausible_email(bad), bad
    started = time.perf_counter()
    assert not _plausible_email("!@!." + "!." * 120)
    assert time.perf_counter() - started < 0.05


def test_the_address_stays_one_left_to_right_unit_in_persian_mail():
    from sokhan.core import mail_templates

    mail = mail_templates.password_reset(
        "name-123@example.com", "https://x/fa/r#token=a.b", 30, "fa"
    )
    assert (
        '<span dir="ltr" style="unicode-bidi:isolate;white-space:nowrap">name-123@example.com'
        in (mail.html)
    )
    assert "\u2066name-123@example.com\u2069" in mail.text
    english = mail_templates.password_reset("name-123@example.com", "https://x/en/r", 30, "en")
    assert "\u2066" not in english.text
