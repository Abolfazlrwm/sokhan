"""Outgoing email: password resets, address verification, security notices.

Three transports, chosen by ``MAIL_BACKEND``:

- ``smtp`` - any SMTP relay (a mail provider, a company server, Gmail with
  an app password). ``SMTP_SECURITY`` picks implicit TLS (``ssl``, usually
  port 465), ``starttls`` (usually 587, the default) or ``none`` (a relay on
  the same host or private network only). TLS always verifies the server
  certificate, STARTTLS never silently falls back to plain text, and
  credentials are never sent over an unencrypted connection.
- ``file`` - each message is written as an ``.eml`` file into
  ``DATA_DIR/mail-outbox``: development without a mail server, and the
  end-to-end tests, which read the links back from there.
- ``none`` - email is off. The dashboard hides "forgot password" and the
  verification notices.

``auto`` (the default) means ``smtp`` when ``SMTP_HOST`` is set and
``none`` otherwise, so existing deployments keep working unchanged.

Messages are sent after the HTTP response (FastAPI background tasks): a
slow relay never delays the request, and response timing does not reveal
whether an address has an account. Delivery failures are logged, never
raised to the user - the user-facing answer is the same either way.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path

from sokhan.config import Settings, get_settings

logger = logging.getLogger("sokhan.mail")

OUTBOX_DIRNAME = "mail-outbox"


class MailError(RuntimeError):
    """A message could not be handed to the configured transport."""


class MailConfigError(MailError):
    """The mail settings are inconsistent; nothing can be sent."""


@dataclass(frozen=True)
class OutgoingMail:
    to: str
    subject: str
    text: str
    html: str
    # RFC 3834 / RFC 5322 language tag for Content-Language.
    language: str = "fa"


def mail_transport(settings: Settings | None = None) -> str:
    """The effective transport: ``smtp``, ``file`` or ``none``."""
    settings = settings or get_settings()
    backend = settings.mail_backend
    if backend == "auto":
        return "smtp" if settings.smtp_host.strip() else "none"
    return backend


def mail_enabled(settings: Settings | None = None) -> bool:
    return mail_transport(settings) != "none"


def sender_address(settings: Settings | None = None) -> str:
    """``MAIL_FROM``, else the SMTP login when it is an address, else a placeholder."""
    settings = settings or get_settings()
    if settings.mail_from.strip():
        return settings.mail_from.strip()
    username = settings.smtp_username.strip()
    if "@" in username:
        return f"Sokhan <{username}>"
    return "Sokhan <no-reply@localhost>"


def check_mail_settings(settings: Settings | None = None) -> None:
    """Raise :class:`MailConfigError` for settings that cannot work safely."""
    settings = settings or get_settings()
    transport = mail_transport(settings)
    if transport == "smtp":
        if not settings.smtp_host.strip():
            raise MailConfigError("MAIL_BACKEND=smtp needs SMTP_HOST")
        if settings.smtp_security == "none" and settings.smtp_username.strip():
            raise MailConfigError(
                "SMTP_SECURITY=none would send SMTP_USERNAME/SMTP_PASSWORD in plain "
                "text; use starttls or ssl"
            )
        if bool(settings.smtp_username.strip()) != bool(settings.smtp_password):
            raise MailConfigError("set both SMTP_USERNAME and SMTP_PASSWORD, or neither")
    if transport != "none":
        _, address = parseaddr(sender_address(settings))
        if "@" not in address:
            raise MailConfigError(f"MAIL_FROM is not a valid address: {sender_address(settings)!r}")
    if settings.require_verified_email and transport == "none":
        raise MailConfigError(
            "REQUIRE_VERIFIED_EMAIL=true needs email delivery (MAIL_BACKEND / SMTP_HOST): "
            "otherwise nobody could ever verify an address"
        )


def describe_mail_settings(settings: Settings | None = None) -> str:
    """One log line about where mail goes (never the credentials)."""
    settings = settings or get_settings()
    transport = mail_transport(settings)
    if transport == "smtp":
        login = "with login" if settings.smtp_username.strip() else "without login"
        return (
            f"email: SMTP {settings.smtp_host}:{settings.smtp_port} "
            f"({settings.smtp_security}, {login}) from {sender_address(settings)}"
        )
    if transport == "file":
        return f"email: written to {outbox_dir(settings)} (MAIL_BACKEND=file, development only)"
    return "email: disabled (set SMTP_HOST to enable password reset and verification)"


def outbox_dir(settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    return Path(settings.data_dir) / OUTBOX_DIRNAME


def build_message(mail: OutgoingMail, settings: Settings | None = None) -> EmailMessage:
    """A multipart/alternative message (plain text first, then HTML)."""
    settings = settings or get_settings()
    sender = sender_address(settings)
    _, sender_email = parseaddr(sender)
    domain = sender_email.rpartition("@")[2] or "localhost"

    message = EmailMessage()
    # EmailMessage rejects CR/LF in header values, so a crafted address or
    # subject cannot inject headers; Address() validates the recipient.
    message["From"] = sender
    message["To"] = Address(addr_spec=mail.to)
    message["Subject"] = mail.subject
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = make_msgid(domain=domain)
    # Transactional mail: no vacation auto-replies back to the sender.
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(mail.text)
    message.add_alternative(mail.html, subtype="html")
    # After the body: set_content() clears every Content-* header.
    message["Content-Language"] = mail.language
    return message


def _smtp_send(message: EmailMessage, settings: Settings) -> None:
    host = settings.smtp_host.strip()
    port = settings.smtp_port
    timeout = settings.smtp_timeout_seconds
    context = ssl.create_default_context()
    username = settings.smtp_username.strip()

    smtp: smtplib.SMTP
    if settings.smtp_security == "ssl":
        smtp = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
    else:
        smtp = smtplib.SMTP(host, port, timeout=timeout)
    try:
        smtp.ehlo()
        if settings.smtp_security == "starttls":
            # Raises SMTPNotSupportedError when the server does not offer
            # STARTTLS: never continue in plain text.
            smtp.starttls(context=context)
            smtp.ehlo()
        if username:
            smtp.login(username, settings.smtp_password)
        smtp.send_message(message)
    finally:
        try:
            smtp.quit()
        except (smtplib.SMTPException, OSError):
            smtp.close()


def _write_to_outbox(message: EmailMessage, settings: Settings) -> Path:
    directory = outbox_dir(settings)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = directory / f"{stamp}-{uuid.uuid4().hex[:8]}.eml"
    partial = target.with_suffix(".part")
    partial.write_bytes(message.as_bytes())
    # Readers (the E2E tests) never see a half-written message.
    os.replace(partial, target)
    return target


def send_mail(mail: OutgoingMail, settings: Settings | None = None) -> None:
    """Deliver ``mail`` now; raises :class:`MailError` on any failure."""
    settings = settings or get_settings()
    transport = mail_transport(settings)
    if transport == "none":
        raise MailConfigError("email delivery is disabled")
    check_mail_settings(settings)
    message = build_message(mail, settings)
    try:
        if transport == "file":
            _write_to_outbox(message, settings)
        else:
            _smtp_send(message, settings)
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise MailError(f"{type(exc).__name__}: {exc}") from exc


def deliver_quietly(mail: OutgoingMail) -> bool:
    """Background-task entry point: send, log the outcome, never raise."""
    try:
        send_mail(mail)
    except MailError as exc:
        # The recipient is personal data: log only its domain.
        domain = mail.to.rpartition("@")[2]
        logger.error("could not send %r to an address at %s: %s", mail.subject, domain, exc)
        return False
    return True
