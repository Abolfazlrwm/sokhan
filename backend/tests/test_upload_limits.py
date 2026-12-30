"""Upload-path abuse regressions (audit SEC-01, SEC-02, SEC-03, SEC-04, SEC-09).

- uploads are streamed to disk instead of read into memory
- queued and processing jobs reserve their minutes, so the monthly
  allowance cannot be overrun by queueing files while usage is still zero
- a file whose metadata understates its length is stopped by the worker at
  the real (decoded) length
- the OpenAI-compatible route never leaks its temp file and validates the
  language; failures never expose raw exception text
"""

import io

import pytest
from sokhan.core import audio
from sokhan.core.audio import EmptyUploadError, UploadTooLargeError, save_upload_stream


class _CountingStream(io.BytesIO):
    """Records the largest single read the server asked for."""

    def __init__(self, data):
        super().__init__(data)
        self.largest_read = 0

    def read(self, size=-1):
        chunk = super().read(size)
        self.largest_read = max(self.largest_read, len(chunk))
        return chunk


def _upload(client, auth, payload, name="clip.wav", **fields):
    return client.post(
        "/jobs",
        files={"file": (name, payload, "audio/wav")},
        data={"language": "fa", **fields},
        headers=auth,
    )


# --- SEC-01: streaming storage ------------------------------------------------


def test_upload_is_copied_in_bounded_blocks(app):
    data = b"x" * (audio.UPLOAD_CHUNK_BYTES * 3 + 17)
    stream = _CountingStream(data)
    path = save_upload_stream(stream, "job-stream", "clip.wav", max_bytes=len(data))
    assert path.read_bytes() == data
    assert stream.largest_read <= audio.UPLOAD_CHUNK_BYTES


def test_oversized_upload_is_cut_off_and_removed(app):
    data = b"x" * (audio.UPLOAD_CHUNK_BYTES + 10)
    with pytest.raises(UploadTooLargeError):
        save_upload_stream(io.BytesIO(data), "job-big", "clip.wav", max_bytes=1024)
    assert list(audio.audio_dir().iterdir()) == []


def test_empty_upload_is_rejected_and_removed(app):
    with pytest.raises(EmptyUploadError):
        save_upload_stream(io.BytesIO(b""), "job-empty", "clip.wav")
    assert list(audio.audio_dir().iterdir()) == []


def test_api_rejects_oversized_upload_with_413(client, auth, monkeypatch):
    from sokhan.config import get_settings

    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    # Under the middleware's multipart allowance, over the file cap.
    response = _upload(client, auth, b"x" * (1024 * 1024 + 100))
    assert response.status_code == 413
    assert list(audio.audio_dir().iterdir()) == []


# --- SEC-02: reservations -----------------------------------------------------


def test_pending_jobs_reserve_the_allowance(client, auth, monkeypatch, wav_factory):
    """Two 6-minute files cannot both be queued against a 10-minute month."""
    from sokhan.config import get_settings

    monkeypatch.setenv("FREE_MINUTES_PER_USER_PER_MONTH", "10")
    get_settings.cache_clear()
    # Keep jobs queued: nothing processes them in this test.
    monkeypatch.setattr("sokhan.api.routes_jobs.enqueue_job", lambda job_id: None)
    monkeypatch.setattr("sokhan.api.routes_jobs.probe_duration_seconds", lambda path: 360.0)

    first = _upload(client, auth, wav_factory(1.0))
    assert first.status_code == 201, first.text

    quota = client.get("/quota", headers=auth).json()
    assert quota["used_minutes"] == 0
    assert quota["reserved_minutes"] == 6
    assert quota["remaining_minutes"] == 4

    second = _upload(client, auth, wav_factory(1.0))
    assert second.status_code == 402
    detail = second.json()["detail"]
    assert detail["code"] == "quota_exceeded"
    assert detail["reserved_minutes"] == 6
    assert detail["requested_minutes"] == 6
    assert detail["remaining_minutes"] == 4
    # The rejected upload left nothing behind; the reserved one is kept.
    assert len(list(audio.audio_dir().iterdir())) == 1


def test_a_file_that_fits_exactly_is_admitted(client, auth, monkeypatch, wav_factory):
    from sokhan.config import get_settings

    monkeypatch.setenv("FREE_MINUTES_PER_USER_PER_MONTH", "10")
    get_settings.cache_clear()
    monkeypatch.setattr("sokhan.api.routes_jobs.enqueue_job", lambda job_id: None)
    monkeypatch.setattr("sokhan.api.routes_jobs.probe_duration_seconds", lambda path: 300.0)

    assert _upload(client, auth, wav_factory(1.0)).status_code == 201
    assert _upload(client, auth, wav_factory(1.0)).status_code == 201
    assert _upload(client, auth, wav_factory(1.0)).status_code == 402


def test_failed_jobs_release_their_reservation(
    client, auth, monkeypatch, wait_for_job, wav_factory
):
    from sokhan.config import get_settings

    monkeypatch.setenv("FREE_MINUTES_PER_USER_PER_MONTH", "10")
    get_settings.cache_clear()

    class BrokenEngine:
        def transcribe(self, samples, sample_rate, language):
            raise RuntimeError("boom")

    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: BrokenEngine())
    job = _upload(client, auth, wav_factory(2.0)).json()
    assert wait_for_job(client, auth, job["id"])["status"] == "failed"
    assert client.get("/quota", headers=auth).json()["reserved_minutes"] == 0


# --- SEC-03: forged metadata duration -----------------------------------------


def test_worker_stops_audio_longer_than_its_metadata(
    client, auth, monkeypatch, fake_engine, wait_for_job, wav_factory
):
    """A 90 s file claiming 30 s on a 1-minute plan is stopped while decoding."""
    from sokhan.config import get_settings

    monkeypatch.setenv("PLAN_FREE_MAX_FILE_MINUTES", "1")
    get_settings.cache_clear()
    monkeypatch.setattr("sokhan.api.routes_jobs.probe_duration_seconds", lambda path: 30.0)

    response = _upload(client, auth, wav_factory(90.0))
    assert response.status_code == 201
    detail = wait_for_job(client, auth, response.json()["id"])
    assert detail["status"] == "failed"
    assert detail["error"].startswith("file_too_long")
    usage = client.get("/quota", headers=auth).json()
    assert usage["used_minutes"] == 0
    assert usage["reserved_minutes"] == 0


def test_honest_metadata_drift_is_tolerated(
    client, auth, monkeypatch, fake_engine, wait_for_job, wav_factory
):
    """Small probe errors on honest files must not fail the job."""
    monkeypatch.setattr("sokhan.api.routes_jobs.probe_duration_seconds", lambda path: 4.0)
    response = _upload(client, auth, wav_factory(8.0))
    detail = wait_for_job(client, auth, response.json()["id"])
    assert detail["status"] == "completed"


def test_unexpected_failures_are_reported_generically(
    client, auth, monkeypatch, wait_for_job, wav_factory
):
    from sokhan.worker.pipeline import GENERIC_FAILURE

    class LeakyEngine:
        def transcribe(self, samples, sample_rate, language):
            raise RuntimeError("cannot open /data/audio/secret-path.mp3")

    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: LeakyEngine())
    job = _upload(client, auth, wav_factory(2.0)).json()
    detail = wait_for_job(client, auth, job["id"])
    assert detail["error"] == GENERIC_FAILURE
    assert "/data" not in detail["error"]


# --- COR-06 -------------------------------------------------------------------


@pytest.mark.parametrize("limit", ["-1", "0", "201", "abc"])
def test_job_list_limit_is_validated(client, auth, limit):
    assert client.get(f"/jobs?limit={limit}", headers=auth).status_code == 422


# --- SEC-04 / COR-03: OpenAI-compatible route ---------------------------------


@pytest.fixture()
def fake_inline_engine(monkeypatch):
    from sokhan.core.transcribe import FakeTranscriber

    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())


def _openai(client, auth, payload, **fields):
    return client.post(
        "/v1/audio/transcriptions",
        files={"file": ("clip.wav", payload, "audio/wav")},
        data={"response_format": "json", **fields},
        headers=auth,
    )


def test_openai_route_removes_temp_file_when_engine_fails(client, auth, monkeypatch, wav_factory):
    class BrokenEngine:
        def transcribe(self, samples, sample_rate, language):
            raise RuntimeError("boom")

    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: BrokenEngine())
    with pytest.raises(RuntimeError):
        _openai(client, auth, wav_factory(2.0))
    assert list(audio.audio_dir().iterdir()) == []


def test_openai_route_rejects_unknown_language(client, auth, fake_inline_engine, wav_factory):
    response = _openai(client, auth, wav_factory(1.0), language="xx-not-a-language")
    assert response.status_code == 422
    assert list(audio.audio_dir().iterdir()) == []


@pytest.mark.parametrize("language", ["en", "auto", "", "FA"])
def test_openai_route_accepts_whisper_languages(
    client, auth, fake_inline_engine, language, wav_factory
):
    assert _openai(client, auth, wav_factory(1.0), language=language).status_code == 200


def test_openai_route_applies_the_same_postprocessing_as_jobs(
    client, auth, monkeypatch, fake_inline_engine, wav_factory
):
    calls = []

    def spy(segments, settings):
        calls.append(len(segments))
        return list(segments)

    monkeypatch.setattr("sokhan.api.routes_openai.postprocess_segments", spy)
    assert _openai(client, auth, wav_factory(1.0)).status_code == 200
    assert calls, "the OpenAI route must run the shared post-processing"


def test_postprocess_runs_polish_after_punctuation(monkeypatch):
    from sokhan.config import Settings
    from sokhan.core import postprocess

    order = []
    monkeypatch.setattr(postprocess, "restore_punctuation", lambda t: order.append("p") or t)
    monkeypatch.setattr(postprocess, "polish_transcript", lambda t: order.append("f") or t)
    postprocess.postprocess_text("سلام", Settings(punctuation_enabled=True, fa_polish=True))
    assert order == ["p", "f"]
    order.clear()
    postprocess.postprocess_text("سلام", Settings(punctuation_enabled=False, fa_polish=False))
    assert order == []


# --- connection and lock hygiene during uploads --------------------------------


@pytest.fixture()
def request_sessions(app):
    """Every DB session the app opens for a request, to inspect mid-request."""
    from sokhan.db import get_db, get_session_factory

    sessions = []

    def tracked_db():
        session = get_session_factory()()
        sessions.append(session)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = tracked_db
    yield sessions
    app.dependency_overrides.clear()


def _open_transactions(sessions):
    return [session.in_transaction() for session in sessions]


def test_job_upload_holds_no_transaction_while_storing_and_probing(
    client, auth, wav_bytes, fake_engine, request_sessions, monkeypatch
):
    import sokhan.api.routes_jobs as routes_jobs

    observed = []
    real_store, real_probe = routes_jobs.store_upload, routes_jobs.probe_duration_seconds

    def store(file, job_id):
        observed.append(("store", _open_transactions(request_sessions)))
        return real_store(file, job_id)

    def probe(path):
        observed.append(("probe", _open_transactions(request_sessions)))
        return real_probe(path)

    monkeypatch.setattr(routes_jobs, "store_upload", store)
    monkeypatch.setattr(routes_jobs, "probe_duration_seconds", probe)
    assert _upload(client, auth, wav_bytes).status_code == 201
    # On PostgreSQL an open transaction here held the account row lock
    # (FOR UPDATE) and a pooled connection for the whole copy and probe.
    assert observed == [("store", [False]), ("probe", [False])]


def test_inline_transcription_holds_no_transaction_while_decoding(
    client, auth, wav_bytes, request_sessions, monkeypatch
):
    import sokhan.api.routes_openai as routes_openai
    from sokhan.core.transcribe import FakeTranscriber

    observed = []
    real_blocks = routes_openai.iter_mono_16k_blocks

    def blocks(path):
        observed.append(_open_transactions(request_sessions))
        return real_blocks(path)

    monkeypatch.setattr(routes_openai, "iter_mono_16k_blocks", blocks)
    monkeypatch.setattr(routes_openai, "get_transcriber", lambda: FakeTranscriber())
    response = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        data={"language": "fa"},
        headers=auth,
    )
    assert response.status_code == 200
    # Decoded twice, once to measure the file and once to transcribe it;
    # neither pass may hold the account row lock or a pooled connection.
    assert observed == [[False], [False]]


def test_exhausted_allowance_is_still_refused_before_storing(
    client, auth, wav_bytes, seeded_user, monkeypatch
):
    import sokhan.api.routes_jobs as routes_jobs
    import sokhan.db as db
    from sokhan.models import Usage

    with db.session_scope() as session:
        session.add(Usage(user_id=seeded_user["id"], job_id=None, seconds=30 * 60))

    def must_not_store(file, job_id):
        raise AssertionError("an exhausted allowance must be refused before storing")

    monkeypatch.setattr(routes_jobs, "store_upload", must_not_store)
    response = _upload(client, auth, wav_bytes)
    assert response.status_code == 402
    assert response.json()["detail"]["code"] == "quota_exceeded"
