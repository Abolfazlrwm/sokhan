"""Crash recovery for the job pipeline (audit COR-04, COR-07).

A worker killed mid-job used to leave the row in ``processing`` forever.
Now the row is claimed with a compare-and-set, kept alive by a heartbeat,
taken over once the heartbeat is stale, capped in attempts, and recovered
on worker/API start. Failed jobs can be retried on their stored audio.
"""

from datetime import timedelta

import pytest
import sokhan.db as db
from sokhan.core.plans import as_aware
from sokhan.core.transcribe import FakeTranscriber
from sokhan.models import Job, JobStatus, utcnow
from sokhan.worker import pipeline, tasks
from sokhan.worker.celery_app import celery_app


def _make_job(user_id, tmp_path, wav_factory, **fields):
    audio_path = tmp_path / f"{fields.get('id', 'job')}.wav"
    audio_path.write_bytes(wav_factory(2.0))
    values = dict(
        user_id=user_id,
        filename="clip.wav",
        stored_path=str(audio_path),
        duration_seconds=2.0,
        status=JobStatus.queued.value,
    )
    values.update(fields)
    with db.session_scope() as session:
        job = Job(**values)
        session.add(job)
        session.flush()
        return job.id


def _job(job_id):
    with db.session_scope() as session:
        job = session.get(Job, job_id)
        session.expunge(job)
        return job


def test_claim_is_exclusive(app, seeded_user, tmp_path, wav_factory):
    job_id = _make_job(seeded_user["id"], tmp_path, wav_factory)
    with db.session_scope() as session:
        assert pipeline.claim_job(session, job_id) is True
        assert pipeline.claim_job(session, job_id) is False
    job = _job(job_id)
    assert job.status == "processing"
    assert job.attempts == 1
    assert job.heartbeat_at is not None


def test_live_processing_job_is_not_run_twice(app, seeded_user, tmp_path, wav_factory):
    job_id = _make_job(
        seeded_user["id"],
        tmp_path,
        wav_factory,
        status=JobStatus.processing.value,
        heartbeat_at=utcnow(),
        attempts=1,
    )
    assert pipeline.process_job(job_id, transcriber=FakeTranscriber()) == "processing"
    assert _job(job_id).attempts == 1


def test_stale_processing_job_is_taken_over_and_completed(app, seeded_user, tmp_path, wav_factory):
    job_id = _make_job(
        seeded_user["id"],
        tmp_path,
        wav_factory,
        status=JobStatus.processing.value,
        heartbeat_at=utcnow() - timedelta(hours=2),
        attempts=1,
    )
    assert pipeline.process_job(job_id, transcriber=FakeTranscriber()) == "completed"
    job = _job(job_id)
    assert job.attempts == 2
    assert job.progress == 100.0


def test_pre_upgrade_processing_rows_without_heartbeat_are_recoverable(
    app, seeded_user, tmp_path, wav_factory
):
    job_id = _make_job(seeded_user["id"], tmp_path, wav_factory, status=JobStatus.processing.value)
    assert pipeline.process_job(job_id, transcriber=FakeTranscriber()) == "completed"


def test_poison_job_is_failed_after_max_attempts(app, seeded_user, tmp_path, wav_factory):
    job_id = _make_job(
        seeded_user["id"],
        tmp_path,
        wav_factory,
        status=JobStatus.processing.value,
        heartbeat_at=utcnow() - timedelta(hours=2),
        attempts=2,  # JOB_MAX_ATTEMPTS default
    )
    assert pipeline.process_job(job_id, transcriber=FakeTranscriber()) == "failed"
    assert _job(job_id).error == pipeline.WORKER_LOST


def test_completed_and_failed_jobs_are_never_reclaimed(app, seeded_user, tmp_path, wav_factory):
    done = _make_job(
        seeded_user["id"], tmp_path, wav_factory, id="done", status=JobStatus.completed.value
    )
    failed = _make_job(
        seeded_user["id"], tmp_path, wav_factory, id="failed", status=JobStatus.failed.value
    )
    assert pipeline.process_job(done, transcriber=FakeTranscriber()) == "completed"
    assert pipeline.process_job(failed, transcriber=FakeTranscriber()) == "failed"


def test_recovery_enqueues_queued_and_stale_jobs_only(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    user = seeded_user["id"]
    queued = _make_job(user, tmp_path, wav_factory, id="q")
    stale = _make_job(
        user,
        tmp_path,
        wav_factory,
        id="s",
        status="processing",
        heartbeat_at=utcnow() - timedelta(hours=1),
    )
    _make_job(user, tmp_path, wav_factory, id="l", status="processing", heartbeat_at=utcnow())
    _make_job(user, tmp_path, wav_factory, id="c", status="completed")
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    assert set(tasks.recover_orphaned_jobs()) == {queued, stale}
    assert set(enqueued) == {queued, stale}


def test_inline_api_start_recovers_orphans(app, seeded_user, tmp_path, wav_factory, monkeypatch):
    from fastapi.testclient import TestClient

    job_id = _make_job(seeded_user["id"], tmp_path, wav_factory)
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    with TestClient(app):
        pass
    assert enqueued == [job_id]


def test_celery_is_configured_for_crash_safety():
    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1


# --- retry endpoint -----------------------------------------------------------


@pytest.fixture()
def failed_job(app, seeded_user, tmp_path, wav_factory):
    from sokhan.core.audio import audio_dir

    path = audio_dir() / "failed-job.wav"
    path.write_bytes(wav_factory(2.0))
    return _make_job(
        seeded_user["id"],
        tmp_path,
        wav_factory,
        id="failed-job",
        stored_path=str(path),
        status=JobStatus.failed.value,
        error="boom",
        attempts=2,
    )


def test_retry_requeues_a_failed_job(client, auth, failed_job, fake_engine, wait_for_job):
    response = client.post(f"/jobs/{failed_job}/retry", headers=auth)
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    detail = wait_for_job(client, auth, failed_job)
    assert detail["status"] == "completed"
    assert detail["error"] is None


def test_retry_refuses_jobs_that_did_not_fail(client, auth, failed_job, fake_engine, wait_for_job):
    client.post(f"/jobs/{failed_job}/retry", headers=auth)
    wait_for_job(client, auth, failed_job)
    assert client.post(f"/jobs/{failed_job}/retry", headers=auth).status_code == 409


def test_retry_needs_the_stored_audio(client, auth, failed_job):
    from pathlib import Path

    Path(_job(failed_job).stored_path).unlink()
    assert client.post(f"/jobs/{failed_job}/retry", headers=auth).status_code == 410


def test_retry_respects_the_monthly_allowance(client, auth, failed_job, monkeypatch):
    from sokhan.config import get_settings

    monkeypatch.setenv("FREE_MINUTES_PER_USER_PER_MONTH", "1")
    get_settings.cache_clear()
    with db.session_scope() as session:
        session.get(Job, failed_job).duration_seconds = 120.0
    response = client.post(f"/jobs/{failed_job}/retry", headers=auth)
    assert response.status_code == 402
    assert _job(failed_job).status == "failed"


def test_retry_is_owner_only(client, failed_job):
    other = client.post(
        "/auth/register", json={"email": "other@example.com", "password": "parool-9876"}
    ).json()
    headers = {"Authorization": f"Bearer {other['api_token']}"}
    assert client.post(f"/jobs/{failed_job}/retry", headers=headers).status_code == 404


# --- broker outages ---------------------------------------------------------


def _broker_down(monkeypatch):
    def refuse(job_id):
        raise ConnectionError("Error 111 connecting to redis:6379. Connection refused.")

    monkeypatch.setattr("sokhan.api.routes_jobs.enqueue_job", refuse)


def test_upload_is_undone_when_the_queue_is_unreachable(client, auth, wav_bytes, monkeypatch):
    from sokhan.core.audio import audio_dir

    _broker_down(monkeypatch)
    response = client.post(
        "/jobs", headers=auth, files={"file": ("voice.wav", wav_bytes, "audio/wav")}
    )
    assert response.status_code == 503
    assert response.headers["retry-after"] == "30"
    # No stranded queued row holding the allowance, no orphaned recording.
    assert client.get("/jobs", headers=auth).json()["total"] == 0
    assert client.get("/quota", headers=auth).json()["reserved_minutes"] == 0
    assert list(audio_dir().iterdir()) == []


def test_upload_survives_an_enqueue_error_after_a_worker_claimed_the_job(
    client, auth, wav_bytes, monkeypatch
):
    def claimed_then_failed(job_id):
        # The message reached the broker (a worker claimed the job), but
        # the publish call still raised, e.g. a confirm timeout.
        with db.session_scope() as session:
            session.get(Job, job_id).status = JobStatus.processing.value
        raise TimeoutError("publish confirm timed out")

    monkeypatch.setattr("sokhan.api.routes_jobs.enqueue_job", claimed_then_failed)
    response = client.post(
        "/jobs", headers=auth, files={"file": ("voice.wav", wav_bytes, "audio/wav")}
    )
    assert response.status_code == 201
    assert _job(response.json()["id"]).status == JobStatus.processing.value


def test_retry_keeps_the_job_failed_when_the_queue_is_unreachable(
    client, auth, failed_job, monkeypatch
):
    _broker_down(monkeypatch)
    response = client.post(f"/jobs/{failed_job}/retry", headers=auth)
    assert response.status_code == 503
    job = _job(failed_job)
    assert job.status == JobStatus.failed.value
    assert job.error == "boom"
    assert client.get("/quota", headers=auth).json()["reserved_minutes"] == 0


# --- periodic orphan sweep (ADR 0006) -----------------------------------------


def test_sweep_republishes_only_jobs_not_published_within_the_stale_window(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    user = seeded_user["id"]
    long_ago = utcnow() - timedelta(hours=2)
    lost = _make_job(user, tmp_path, wav_factory, id="lost", published_at=long_ago)
    legacy = _make_job(user, tmp_path, wav_factory, id="legacy", created_at=long_ago)
    _make_job(user, tmp_path, wav_factory, id="fresh", published_at=utcnow())
    stale = _make_job(
        user,
        tmp_path,
        wav_factory,
        id="stale",
        status="processing",
        heartbeat_at=long_ago,
        published_at=long_ago,
    )
    _make_job(
        user,
        tmp_path,
        wav_factory,
        id="alive",
        status="processing",
        heartbeat_at=utcnow(),
        published_at=long_ago,
    )
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    assert set(tasks.sweep_orphaned_jobs()) == {lost, legacy, stale}
    assert set(enqueued) == {lost, legacy, stale}
    assert as_aware(_job(lost).published_at) > long_ago


def test_sweep_does_not_republish_a_backlog_every_period(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    job_id = _make_job(
        seeded_user["id"], tmp_path, wav_factory, published_at=utcnow() - timedelta(hours=1)
    )
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    assert tasks.sweep_orphaned_jobs() == [job_id]
    # Still queued (a long backlog), but published just now: left alone.
    assert tasks.sweep_orphaned_jobs() == []
    assert enqueued == [job_id]


def test_concurrent_sweepers_publish_a_job_once(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    job_id = _make_job(
        seeded_user["id"], tmp_path, wav_factory, published_at=utcnow() - timedelta(hours=1)
    )
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    # Both sweepers read the candidate list before either stamps it.
    candidates = tasks.orphaned_jobs(utcnow() - timedelta(seconds=1800))
    monkeypatch.setattr(tasks, "orphaned_jobs", lambda published_before=None: candidates)
    first = tasks.sweep_orphaned_jobs()
    second = tasks.sweep_orphaned_jobs()
    assert first == [job_id]
    assert second == []
    assert enqueued == [job_id]


def test_sweep_skips_a_job_claimed_after_it_was_listed(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    job_id = _make_job(
        seeded_user["id"], tmp_path, wav_factory, published_at=utcnow() - timedelta(hours=1)
    )
    candidates = tasks.orphaned_jobs(utcnow() - timedelta(seconds=1800))
    with db.session_scope() as session:
        assert pipeline.claim_job(session, job_id)
    monkeypatch.setattr(tasks, "orphaned_jobs", lambda published_before=None: candidates)
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    assert tasks.sweep_orphaned_jobs() == []
    assert enqueued == []


def test_sweep_retries_next_pass_when_the_broker_is_down(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    user = seeded_user["id"]
    long_ago = utcnow() - timedelta(hours=1)
    # Lost a few minutes after upload: queued_at is recent, the publication old.
    first = _make_job(
        user, tmp_path, wav_factory, id="a", queued_at=utcnow(), published_at=long_ago
    )
    _make_job(user, tmp_path, wav_factory, id="b", published_at=long_ago)
    attempts = []

    def refuse(job_id):
        attempts.append(job_id)
        raise ConnectionError("broker down")

    monkeypatch.setattr(tasks, "enqueue_job", refuse)
    assert tasks.sweep_orphaned_jobs() == []
    assert len(attempts) == 1  # stops at the first failure
    # Stamp undone to the old value: still eligible on the next pass.
    assert as_aware(_job(first).published_at) == long_ago
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    assert len(tasks.sweep_orphaned_jobs()) == 2
    assert len(enqueued) == 2


def test_startup_recovery_stamps_the_publication(
    app, seeded_user, tmp_path, wav_factory, monkeypatch
):
    job_id = _make_job(seeded_user["id"], tmp_path, wav_factory, published_at=utcnow())
    enqueued = []
    monkeypatch.setattr(tasks, "enqueue_job", enqueued.append)
    # Startup ignores the publication age (the broker may have lost everything)...
    assert tasks.recover_orphaned_jobs() == [job_id]
    # ...and the sweep right after it does not publish the job again.
    assert tasks.sweep_orphaned_jobs() == []
    assert enqueued == [job_id]


def test_orphan_sweeper_runs_periodically_and_survives_errors():
    import threading

    calls = []
    done = threading.Event()

    def flaky_sweep():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database restarting")
        if len(calls) >= 3:
            done.set()

    sweeper = tasks.OrphanSweeper(0.01, sweep=flaky_sweep)
    sweeper.start()
    try:
        assert done.wait(5)
    finally:
        sweeper.stop()
    count = len(calls)
    threading.Event().wait(0.05)
    assert len(calls) == count  # stopped for good


def test_worker_start_launches_the_sweeper_and_shutdown_stops_it(app, monkeypatch):
    started = []
    monkeypatch.setattr(tasks, "recover_orphaned_jobs", lambda: [])
    monkeypatch.setattr(tasks.OrphanSweeper, "start", lambda self: started.append(self))
    monkeypatch.setattr(tasks.OrphanSweeper, "stop", lambda self, timeout=5.0: None)
    tasks._recover_on_worker_start()
    assert len(started) == 1
    assert started[0].interval == 300
    tasks._stop_sweeper()
    assert tasks._sweeper is None


def test_sweep_can_be_disabled(app, monkeypatch):
    from sokhan.config import get_settings

    monkeypatch.setenv("JOB_SWEEP_INTERVAL_SECONDS", "0")
    get_settings.cache_clear()
    started = []
    monkeypatch.setattr(tasks, "recover_orphaned_jobs", lambda: [])
    monkeypatch.setattr(tasks.OrphanSweeper, "start", lambda self: started.append(self))
    tasks._recover_on_worker_start()
    assert started == []
    assert tasks._sweeper is None


def test_upload_and_retry_record_queue_timestamps(client, auth, wav_bytes, failed_job, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_jobs.enqueue_job", lambda job_id: None)
    created = client.post(
        "/jobs", headers=auth, files={"file": ("voice.wav", wav_bytes, "audio/wav")}
    ).json()["id"]
    job = _job(created)
    assert job.queued_at is not None
    assert job.published_at == job.queued_at
    with db.session_scope() as session:
        session.get(Job, failed_job).created_at = utcnow() - timedelta(days=7)
    assert client.post(f"/jobs/{failed_job}/retry", headers=auth).status_code == 202
    retried = _job(failed_job)
    assert retried.queued_at is not None
    assert retried.published_at == retried.queued_at
