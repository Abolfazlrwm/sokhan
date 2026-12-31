import threading

import pytest
from fastapi.testclient import TestClient
from sokhan.core.transcribe import FakeTranscriber
from sokhan.db import session_scope
from sokhan.models import Usage


def _headers(seeded_user):
    return {"Authorization": f"Bearer {seeded_user['token']}"}


def _post(client, seeded_user, wav_bytes, **overrides):
    data = {"language": "fa", "response_format": "json"}
    data.update(overrides)
    return client.post(
        "/v1/audio/transcriptions",
        files={"file": ("test.wav", wav_bytes, "audio/wav")},
        data=data,
        headers=_headers(seeded_user),
    )


def test_transcriptions_json_with_fake_engine(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    response = _post(client, seeded_user, wav_bytes)

    assert response.status_code == 200
    body = response.json()
    # Punctuation restoration applies to every product surface, including
    # the OpenAI-compatible endpoint.
    assert body["text"] == "سلام بر تو."
    assert body["model"] == "tinyasr:fa"


def test_a_language_the_engine_does_not_decode_is_refused(
    client, seeded_user, wav_bytes, monkeypatch
):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    refused = _post(client, seeded_user, wav_bytes, language="de")

    assert refused.status_code == 422
    assert "auto, en, fa" in refused.json()["detail"]
    assert _post(client, seeded_user, wav_bytes, language="en").status_code == 200


def test_whisper_decodes_the_other_languages(app_factory, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    with TestClient(app_factory(ENGINE="whisper")) as client:
        response = _post(client, seeded_user, wav_bytes, language="de")

    assert response.status_code == 200
    assert response.json()["model"].startswith("whisper-")


def test_transcriptions_text_format(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    response = _post(client, seeded_user, wav_bytes, response_format="text")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert response.text == "سلام بر تو."


def test_transcriptions_srt_format(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    response = _post(client, seeded_user, wav_bytes, response_format="srt")

    assert response.status_code == 200
    assert "00:00:00,000 --> " in response.text
    assert "سلام بر تو" in response.text


def test_transcriptions_vtt_format(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    response = _post(client, seeded_user, wav_bytes, response_format="vtt")

    assert response.status_code == 200
    assert "text/vtt" in response.headers["content-type"]
    assert response.text.startswith("WEBVTT")
    assert "00:00:00.000 --> " in response.text
    assert "سلام بر تو" in response.text


def test_transcriptions_verbose_json(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    response = _post(client, seeded_user, wav_bytes, response_format="verbose_json")
    body = response.json()

    assert body["language"] == "fa"
    assert body["duration"] == pytest.approx(2.0, abs=0.2)
    assert len(body["segments"]) == 1
    assert body["segments"][0]["text"] == "سلام بر تو."
    assert body["segments"][0]["confidence"] == 0.962


def test_transcriptions_requires_token(client, wav_bytes):
    response = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("test.wav", wav_bytes, "audio/wav")},
    )
    assert response.status_code == 401


def test_transcriptions_rejects_unknown_response_format(client, seeded_user, wav_bytes):
    response = _post(client, seeded_user, wav_bytes, response_format="xml")
    assert response.status_code == 422


def test_transcriptions_rejects_empty_file(client, seeded_user):
    response = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("test.wav", b"", "audio/wav")},
        data={"language": "fa"},
        headers=_headers(seeded_user),
    )
    assert response.status_code == 422


def test_transcriptions_returns_402_when_quota_exhausted(
    client, seeded_user, wav_bytes, monkeypatch
):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())
    with session_scope() as session:
        session.add(Usage(user_id=seeded_user["id"], job_id=None, seconds=30 * 60))

    response = _post(client, seeded_user, wav_bytes)

    assert response.status_code == 402
    assert response.json()["detail"]["code"] == "quota_exceeded"


def test_transcriptions_records_usage(client, seeded_user, wav_bytes, monkeypatch):
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: FakeTranscriber())

    _post(client, seeded_user, wav_bytes)

    with session_scope() as session:
        total = sum(
            usage.seconds for usage in session.query(Usage).filter_by(user_id=seeded_user["id"])
        )
    assert total == pytest.approx(2.0, abs=0.2)


class _CountingTranscriber(FakeTranscriber):
    def __init__(self):
        self.calls = 0

    def transcribe(self, samples, sample_rate, language):
        self.calls += 1
        return super().transcribe(samples, sample_rate, language)


def _count_decoded_seconds(monkeypatch):
    """Total audio the route decodes, over every pass."""
    import sokhan.api.routes_openai as routes_openai

    real_blocks = routes_openai.iter_mono_16k_blocks
    decoded = {"seconds": 0.0}

    def blocks(path):
        for block in real_blocks(path):
            decoded["seconds"] += block.size / 16000
            yield block

    monkeypatch.setattr(routes_openai, "iter_mono_16k_blocks", blocks)
    return decoded


def test_a_file_over_the_plan_cap_is_refused_from_its_metadata(
    app_factory, seeded_user, wav_factory, monkeypatch
):
    app = app_factory(PLAN_FREE_MAX_FILE_MINUTES="1")
    engine = _CountingTranscriber()
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: engine)
    decoded = _count_decoded_seconds(monkeypatch)

    with TestClient(app) as client:
        response = _post(client, seeded_user, wav_factory(180.0))

    assert response.status_code == 402
    detail = response.json()["detail"]
    assert detail["code"] == "file_too_long"
    assert detail["file_minutes"] == pytest.approx(3.0, abs=0.1)
    assert decoded["seconds"] == 0
    assert engine.calls == 0


def test_decoding_stops_past_the_cap_when_metadata_understates_it(
    app_factory, seeded_user, wav_factory, monkeypatch
):
    app = app_factory(PLAN_FREE_MAX_FILE_MINUTES="1")
    engine = _CountingTranscriber()
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: engine)
    monkeypatch.setattr(
        "sokhan.api.routes_openai.probe_duration_seconds", lambda path, allow_full_decode: 5.0
    )
    decoded = _count_decoded_seconds(monkeypatch)

    with TestClient(app) as client:
        response = _post(client, seeded_user, wav_factory(180.0))

    assert response.status_code == 402
    assert response.json()["detail"]["code"] == "file_too_long"
    # 30-second blocks: counting ends in the block that crosses one minute.
    assert decoded["seconds"] == pytest.approx(90.0)
    assert engine.calls == 0


class _BlockingTranscriber(FakeTranscriber):
    """Holds the first transcription until released, so requests overlap."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def transcribe(self, samples, sample_rate, language):
        self.entered.set()
        assert self.release.wait(15), "test never released the transcription"
        return super().transcribe(samples, sample_rate, language)


def _post_in_thread(client, headers, wav, results, name):
    def run():
        results[name] = client.post(
            "/v1/audio/transcriptions",
            files={"file": (f"{name}.wav", wav, "audio/wav")},
            data={"language": "fa"},
            headers=headers,
        )

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def test_concurrent_inline_requests_cannot_overrun_the_allowance(
    app_factory, seeded_user, wav_factory, monkeypatch
):
    app = app_factory(FREE_MINUTES_PER_USER_PER_MONTH="1")
    engine = _BlockingTranscriber()
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: engine)
    headers = _headers(seeded_user)
    results = {}
    with TestClient(app) as client:
        first = _post_in_thread(client, headers, wav_factory(50.0), results, "first")
        assert engine.entered.wait(15)
        # 50 s are already charged, so another 50 s cannot fit in one minute.
        second = client.post(
            "/v1/audio/transcriptions",
            files={"file": ("second.wav", wav_factory(50.0), "audio/wav")},
            data={"language": "fa"},
            headers=headers,
        )
        engine.release.set()
        first.join(15)
        quota = client.get("/quota", headers=headers).json()
    assert second.status_code == 402
    assert second.json()["detail"]["code"] == "quota_exceeded"
    assert results["first"].status_code == 200
    assert quota["used_minutes"] == pytest.approx(50 / 60, abs=0.01)


def test_a_failed_inline_transcription_is_refunded(client, seeded_user, wav_bytes, monkeypatch):
    class BrokenEngine(FakeTranscriber):
        def transcribe(self, samples, sample_rate, language):
            raise RuntimeError("engine crashed")

    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: BrokenEngine())
    with pytest.raises(RuntimeError, match="engine crashed"):
        _post(client, seeded_user, wav_bytes)
    assert client.get("/quota", headers=_headers(seeded_user)).json()["used_minutes"] == 0


def test_inline_transcriptions_beyond_the_cap_get_429(
    app_factory, seeded_user, wav_bytes, monkeypatch
):
    app = app_factory(INLINE_MAX_CONCURRENCY="1")
    engine = _BlockingTranscriber()
    monkeypatch.setattr("sokhan.api.routes_openai.get_transcriber", lambda: engine)
    headers = _headers(seeded_user)
    results = {}
    with TestClient(app) as client:
        first = _post_in_thread(client, headers, wav_bytes, results, "first")
        assert engine.entered.wait(15)
        busy = client.post(
            "/v1/audio/transcriptions",
            files={"file": ("busy.wav", wav_bytes, "audio/wav")},
            data={"language": "fa"},
            headers=headers,
        )
        engine.release.set()
        first.join(15)
        after = client.post(
            "/v1/audio/transcriptions",
            files={"file": ("after.wav", wav_bytes, "audio/wav")},
            data={"language": "fa"},
            headers=headers,
        )
    assert busy.status_code == 429
    assert busy.headers["retry-after"] == "30"
    assert "POST /jobs" in busy.json()["detail"]
    assert results["first"].status_code == 200
    assert after.status_code == 200  # the slot was released
