"""Every timestamp leaves the API in UTC with its offset.

SQLite drops the zone of a stored timestamp and hands back naive UTC; an ISO
string without an offset is read by browsers as *local* time, so a Tehran
user saw every job three and a half hours early (and near midnight on the
wrong day). PostgreSQL returns aware values; both must serialize the same.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sokhan.core.transcribe import FakeTranscriber, set_transcriber
from sokhan.core.webhooks import build_payload
from sokhan.models import as_aware


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"{value!r} has no UTC offset"
    assert parsed.utcoffset() == timedelta(0)
    return parsed


@pytest.fixture()
def fake_engine():
    set_transcriber(FakeTranscriber())
    yield
    set_transcriber(None)


def test_as_aware_attaches_utc_to_naive_values_only():
    naive = datetime(2026, 12, 9, 23, 25, 22)
    assert as_aware(naive) == naive.replace(tzinfo=timezone.utc)
    tehran = timezone(timedelta(hours=3, minutes=30))
    aware = datetime(2026, 12, 10, 2, 55, tzinfo=tehran)
    assert as_aware(aware) is aware
    assert as_aware(None) is None


def test_job_timestamps_carry_their_offset(client, auth, wav_bytes, fake_engine, wait_for_job):
    created = client.post(
        "/jobs", headers=auth, files={"file": ("salam.wav", wav_bytes, "audio/wav")}
    )
    assert created.status_code == 201
    job_id = created.json()["id"]

    detail = wait_for_job(client, auth, job_id)
    assert detail["status"] == "completed"
    started = _aware(detail["created_at"])
    finished = _aware(detail["completed_at"])
    assert finished >= started
    assert abs(datetime.now(timezone.utc) - started) < timedelta(minutes=5)

    listed = client.get("/jobs", headers=auth).json()
    items = listed["items"] if isinstance(listed, dict) else listed
    assert all(_aware(item["created_at"]) for item in items)


def test_the_data_export_and_webhooks_use_utc_offsets(
    client, auth, wav_bytes, fake_engine, wait_for_job
):
    created = client.post(
        "/jobs", headers=auth, files={"file": ("salam.wav", wav_bytes, "audio/wav")}
    )
    wait_for_job(client, auth, created.json()["id"])
    exported = client.get("/account/export", headers=auth).json()
    _aware(exported["exported_at"])
    _aware(exported["account"]["created_at"])
    assert all(_aware(job["created_at"]) for job in exported["jobs"])

    class _Job:
        id = "job-1"
        status = "completed"
        language = "fa"
        duration_seconds = 1.0
        text = "سلام"
        callback_url = None
        completed_at = datetime(2026, 12, 9, 23, 27, 17)  # naive, as SQLite returns it

    payload = build_payload(_Job(), "job.completed", api_base_url="https://api.example")
    assert _aware(payload["completed_at"]) == datetime(2026, 12, 9, 23, 27, 17, tzinfo=timezone.utc)
