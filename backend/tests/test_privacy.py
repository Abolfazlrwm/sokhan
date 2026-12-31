"""Audio retention, data export, account deletion and the operator CLI."""

import json
import threading
from datetime import timedelta
from pathlib import Path

import pytest
import sokhan.db as db
from sokhan.cli import main as cli
from sokhan.config import get_settings
from sokhan.core.retention import purge_expired_audio
from sokhan.models import Job, Segment, Usage, User, utcnow


def _stored_job(user_id, wav_factory, *, age_days, status="completed", job_id="old-job"):
    from sokhan.core.audio import audio_dir

    path = audio_dir() / f"{job_id}.wav"
    path.write_bytes(wav_factory(1.0))
    created = utcnow() - timedelta(days=age_days)
    with db.session_scope() as session:
        session.add(
            Job(
                id=job_id,
                user_id=user_id,
                filename="talk.wav",
                stored_path=str(path),
                status=status,
                text="سلام دنیا",
                created_at=created,
                completed_at=created,
            )
        )
    return path


@pytest.fixture()
def retention(monkeypatch):
    monkeypatch.setenv("AUDIO_RETENTION_DAYS", "30")
    get_settings.cache_clear()


def test_audio_is_kept_for_seven_days_by_default(app, seeded_user, wav_factory):
    expired = _stored_job(seeded_user["id"], wav_factory, age_days=8, job_id="expired")
    recent = _stored_job(seeded_user["id"], wav_factory, age_days=6, job_id="recent")
    assert purge_expired_audio() == 1
    assert not expired.exists() and recent.exists()


def test_zero_keeps_audio_until_the_job_is_deleted(app, seeded_user, wav_factory, monkeypatch):
    monkeypatch.setenv("AUDIO_RETENTION_DAYS", "0")
    get_settings.cache_clear()
    path = _stored_job(seeded_user["id"], wav_factory, age_days=400)
    assert purge_expired_audio() == 0
    assert path.exists()


def test_inline_jobs_purge_expired_audio(app, seeded_user, wav_factory, monkeypatch):
    from sokhan.worker import tasks

    expired = _stored_job(seeded_user["id"], wav_factory, age_days=8)
    processed = []
    monkeypatch.setattr(tasks, "process_job", processed.append)
    tasks.enqueue_job("next-job")
    for thread in threading.enumerate():
        if thread.name == "sokhan-job-next-job":
            thread.join(5)
    assert processed == ["next-job"]
    assert not expired.exists()


def test_expired_audio_is_removed_and_transcript_kept(
    app, seeded_user, wav_factory, retention, client, auth
):
    old = _stored_job(seeded_user["id"], wav_factory, age_days=31, job_id="old")
    fresh = _stored_job(seeded_user["id"], wav_factory, age_days=2, job_id="fresh")
    running = _stored_job(
        seeded_user["id"], wav_factory, age_days=90, status="processing", job_id="running"
    )
    assert purge_expired_audio(dry_run=True) == 1
    assert old.exists()
    assert purge_expired_audio() == 1
    assert not old.exists() and fresh.exists() and running.exists()
    assert purge_expired_audio() == 0  # idempotent

    detail = client.get("/jobs/old", headers=auth).json()
    assert detail["audio_available"] is False
    assert detail["audio_deleted_at"]
    assert detail["text"] == "سلام دنیا"
    assert client.get("/jobs/fresh", headers=auth).json()["audio_available"] is True


def test_purged_failed_job_cannot_be_retried(
    app, seeded_user, wav_factory, retention, client, auth
):
    _stored_job(seeded_user["id"], wav_factory, age_days=31, status="failed", job_id="gone")
    purge_expired_audio()
    response = client.post("/jobs/gone/retry", headers=auth)
    assert response.status_code == 410


def test_cli_purge_and_stats(app, seeded_user, wav_factory, retention, capsys):
    _stored_job(seeded_user["id"], wav_factory, age_days=45)
    assert cli(["purge-audio", "--dry-run"]) == 0
    assert "would remove the audio of 1" in capsys.readouterr().out
    assert cli(["purge-audio"]) == 0
    assert "removed the audio of 1" in capsys.readouterr().out
    assert cli(["stats"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["accounts"] == 1
    assert stats["jobs"] == {"completed": 1}


def test_cli_migrate_reports_head(app, capsys):
    from sokhan.migrate import head_revision

    assert cli(["migrate"]) == 0
    assert head_revision() in capsys.readouterr().out


def test_export_contains_everything_but_secrets(app, seeded_user, wav_factory, client, auth):
    _stored_job(seeded_user["id"], wav_factory, age_days=1)
    with db.session_scope() as session:
        session.add(Segment(job_id="old-job", position=0, start=0.0, end=1.0, text="سلام دنیا"))
        session.add(Usage(user_id=seeded_user["id"], job_id="old-job", seconds=60.0))
    response = client.get("/account/export", headers=auth)
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    document = response.json()
    assert document["format"] == "sokhan-export/1"
    assert document["account"]["email"] == "sara@example.com"
    assert document["jobs"][0]["text"] == "سلام دنیا"
    assert document["jobs"][0]["segments"][0]["text"] == "سلام دنیا"
    assert document["usage"][0]["seconds"] == 60.0
    raw = response.text
    assert "password" not in raw and "token" not in raw


def test_export_requires_authentication(client):
    assert client.get("/account/export").status_code == 401


def _delete(client, headers, **body):
    return client.request("DELETE", "/account", json=body, headers=headers)


def test_delete_requires_matching_email_and_password(app, client, auth):
    assert _delete(client, auth, confirm="other@example.com").status_code == 422
    assert _delete(client, auth, confirm="sara@example.com").status_code == 403
    wrong = _delete(client, auth, confirm="sara@example.com", password="nope-nope")
    assert wrong.status_code == 403


def test_delete_removes_account_jobs_usage_and_audio(app, seeded_user, wav_factory, client, auth):
    path = _stored_job(seeded_user["id"], wav_factory, age_days=1)
    with db.session_scope() as session:
        session.add(Segment(job_id="old-job", position=0, start=0.0, end=1.0, text="x"))
        session.add(Usage(user_id=seeded_user["id"], job_id="old-job", seconds=5.0))
    response = _delete(client, auth, confirm="SARA@example.com", password="parool-1234")
    assert response.status_code == 204
    assert not Path(path).exists()
    with db.session_scope() as session:
        assert session.query(User).count() == 0
        assert session.query(Job).count() == 0
        assert session.query(Segment).count() == 0
        assert session.query(Usage).count() == 0
    assert client.get("/quota", headers=auth).status_code == 401


def test_telegram_accounts_confirm_with_delete(app, client, monkeypatch):
    monkeypatch.setenv("BOT_API_SECRET", "bot-secret")
    get_settings.cache_clear()
    body = client.post(
        "/auth/telegram", json={"telegram_id": 777}, headers={"X-Bot-Secret": "bot-secret"}
    ).json()
    headers = {"Authorization": f"Bearer {body['api_token']}"}
    assert _delete(client, headers, confirm=body["email"]).status_code == 422
    assert _delete(client, headers, confirm="DELETE").status_code == 204


def test_delete_only_touches_the_callers_data(app, seeded_user, wav_factory, client, auth):
    other = client.post(
        "/auth/register", json={"email": "other@example.com", "password": "parool-5678"}
    ).json()
    keep = _stored_job(seeded_user["id"], wav_factory, age_days=1, job_id="keep")
    headers = {"Authorization": f"Bearer {other['api_token']}"}
    assert (
        _delete(client, headers, confirm="other@example.com", password="parool-5678").status_code
        == 204
    )
    assert keep.exists()
    assert client.get("/jobs/keep", headers=auth).status_code == 200


def test_export_query_count_does_not_grow_with_the_archive(app, seeded_user, client, auth):
    from sqlalchemy import event

    def seed(count, offset):
        with db.session_scope() as session:
            for index in range(offset, offset + count):
                session.add(
                    Job(
                        id=f"job-{index}",
                        user_id=seeded_user["id"],
                        filename=f"talk-{index}.wav",
                        stored_path=f"/nonexistent/{index}.wav",
                        status="completed",
                        text="سلام",
                    )
                )
                session.add(
                    Segment(job_id=f"job-{index}", position=0, start=0.0, end=1.0, text="سلام")
                )

    def statements_for_export():
        statements = []
        engine = db.get_engine()

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            response = client.get("/account/export", headers=auth)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert response.status_code == 200
        return len(statements), len(response.json()["jobs"])

    seed(3, 0)
    small_count, small_jobs = statements_for_export()
    seed(30, 3)
    large_count, large_jobs = statements_for_export()
    assert (small_jobs, large_jobs) == (3, 33)
    assert large_count == small_count
