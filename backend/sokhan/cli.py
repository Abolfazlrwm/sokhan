"""Operator commands: ``sokhan <command>`` or ``python -m sokhan.cli <command>``.

- ``migrate``      upgrade the database schema to the current head
- ``purge-audio``  apply the audio retention policy now (``--dry-run``)
- ``recover-jobs`` re-enqueue queued and stalled jobs (after a broker loss)
- ``stats``        jobs by status, accounts and transcribed hours
- ``send-test-email ADDRESS`` check the SMTP settings by sending one message
"""

from __future__ import annotations

import argparse
import json
import sys

from sokhan.config import get_settings


def _migrate(_: argparse.Namespace) -> int:
    from sokhan.db import get_engine
    from sokhan.migrate import upgrade_database

    print(f"database at revision {upgrade_database(get_engine())}")
    return 0


def _purge(args: argparse.Namespace) -> int:
    from sokhan.core.retention import purge_expired_audio

    days = get_settings().audio_retention_days
    if days <= 0:
        print("AUDIO_RETENTION_DAYS is 0: retention is disabled, nothing to do")
        return 0
    total = 0
    while True:
        count = purge_expired_audio(limit=500, dry_run=args.dry_run)
        total += count
        if args.dry_run or count < 500:
            break
    verb = "would remove" if args.dry_run else "removed"
    print(f"{verb} the audio of {total} job(s) older than {days} days")
    return 0


def _recover(_: argparse.Namespace) -> int:
    from sokhan.worker.tasks import recover_orphaned_jobs

    print(f"re-enqueued {len(recover_orphaned_jobs())} job(s)")
    return 0


def _stats(_: argparse.Namespace) -> int:
    from sqlalchemy import func, select

    from sokhan.db import session_scope
    from sokhan.models import Job, Usage, User

    with session_scope() as session:
        rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
        by_status = {status: count for status, count in rows}
        seconds = session.scalar(select(func.coalesce(func.sum(Usage.seconds), 0.0))) or 0.0
        accounts = session.scalar(select(func.count()).select_from(User)) or 0
    print(
        json.dumps(
            {
                "jobs": by_status,
                "accounts": accounts,
                "transcribed_hours": round(seconds / 3600, 2),
            },
            indent=2,
        )
    )
    return 0


def _send_test_email(args: argparse.Namespace) -> int:
    from sokhan.core.mail import (
        MailError,
        OutgoingMail,
        describe_mail_settings,
        mail_enabled,
        send_mail,
    )

    print(describe_mail_settings())
    if not mail_enabled():
        return 1
    body = (
        "This is a test message from your Sokhan server: outgoing email works.\n\n"
        "این یک پیام آزمایشی از سرور سخن است: ارسال ایمیل کار می‌کند.\n"
    )
    try:
        send_mail(
            OutgoingMail(
                to=args.address,
                subject="Sokhan test email · ایمیل آزمایشی سخن",
                text=body,
                html=f"<p>{body.replace(chr(10), '<br>')}</p>",
                language="en",
            )
        )
    except (MailError, ValueError) as exc:
        print(f"sending failed: {exc}", file=sys.stderr)
        return 1
    print(f"sent a test message to {args.address}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sokhan", description="Sokhan operator commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="upgrade the database schema").set_defaults(run=_migrate)
    purge = commands.add_parser("purge-audio", help="apply AUDIO_RETENTION_DAYS now")
    purge.add_argument("--dry-run", action="store_true", help="only count what would go")
    purge.set_defaults(run=_purge)
    commands.add_parser("recover-jobs", help="re-enqueue orphaned jobs").set_defaults(run=_recover)
    commands.add_parser("stats", help="print usage statistics as JSON").set_defaults(run=_stats)
    test_mail = commands.add_parser("send-test-email", help="check the SMTP settings")
    test_mail.add_argument("address", help="where to send the test message")
    test_mail.set_defaults(run=_send_test_email)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
