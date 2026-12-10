"""End-to-end consistency of owner edits, restoration and optimistic concurrency."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest
from docx import Document
from sokhan.db import session_scope
from sokhan.models import Job, Segment

SOURCE = "امروز به تهران رفتیم."
FIXED = "امروز به تبریز رفتیم."
SECOND = "سفر کوتاهی بود."
SUMMARY = "خلاصهٔ متن اولیه"


@pytest.fixture()
def job_id(seeded_user):
    with session_scope() as session:
        job = Job(
            user_id=seeded_user["id"],
            status="completed",
            filename="voice.wav",
            stored_path="unused",
            text=SOURCE + "\n" + SECOND,
            summary=SUMMARY,
        )
        session.add(job)
        session.flush()
        session.add_all(
            [
                Segment(job_id=job.id, position=0, start=0, end=1.2, text=SOURCE, confidence=0.2),
                Segment(
                    job_id=job.id, position=1, start=1.2, end=2.7, text=SECOND, confidence=0.96
                ),
            ]
        )
        return job.id


def correction(client, auth, job_id, position, revision, value):
    return client.patch(
        f"/jobs/{job_id}/segments/{position}",
        headers=auth,
        json={"expected_revision": revision, "text": value},
    )


def test_correction_updates_every_export_search_and_provenance(client, auth, job_id):
    response = correction(client, auth, job_id, 1, 0, FIXED)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["text"] == FIXED + "\n" + SECOND
    assert detail["transcript_revision"] == 1
    assert detail["summary"] is None and detail["summary_outdated"]
    cue = detail["segments"][0]
    assert cue["original_text"] == SOURCE and cue["confidence"] is None
    assert (cue["start"], cue["end"]) == (0, 1.2)
    assert client.get(f"/jobs/{job_id}/summary", headers=auth).status_code == 409
    assert client.get("/search", params={"q": "تبریز"}, headers=auth).json()["total"] == 1
    assert client.get("/search", params={"q": "تهران"}, headers=auth).json()["total"] == 0
    for fmt in ["txt", "srt", "vtt", "json", "docx"]:
        export = client.get(f"/jobs/{job_id}/transcript", params={"format": fmt}, headers=auth)
        assert export.status_code == 200
        if fmt == "docx":
            rendered = "\n".join(p.text for p in Document(BytesIO(export.content)).paragraphs)
        else:
            rendered = export.text
        assert FIXED in rendered and SOURCE not in rendered and "⚠" not in rendered
        if fmt == "json":
            assert export.json()["segments"][0]["edited"]
            assert export.json()["segments"][0]["confidence"] is None
    account = client.get("/account/export", headers=auth).json()["jobs"][0]
    assert account["segments"][0]["original_text"] == SOURCE
    assert account["original_summary"] == SUMMARY


def test_original_and_summary_survive_multiple_corrections(client, auth, job_id):
    correction(client, auth, job_id, 1, 0, FIXED)
    correction(client, auth, job_id, 2, 1, "روز بعد برگشتیم.")
    rereview = correction(client, auth, job_id, 1, 2, "بعداً به تبریز رفتیم.").json()
    assert rereview["segments"][0]["original_text"] == SOURCE
    partial = correction(client, auth, job_id, 2, 3, None).json()
    assert partial["summary_outdated"] and partial["summary"] is None
    restored = correction(client, auth, job_id, 1, 4, None).json()
    assert restored["text"] == SOURCE + "\n" + SECOND
    assert restored["summary"] == SUMMARY and not restored["summary_outdated"]
    assert restored["segments"][0]["confidence"] == 0.2
    assert restored["segments"][0]["original_text"] is None
    assert correction(client, auth, job_id, 1, 5, SOURCE).json()["transcript_revision"] == 5


def test_guards_and_failed_writes_do_not_consume_a_revision(client, auth, job_id, auth_headers_for):
    other = auth_headers_for(client)
    assert correction(client, other, job_id, 1, 0, FIXED).status_code == 404
    assert correction(client, auth, job_id, 99, 0, FIXED).status_code == 404
    for invalid in ["   ", "x" * 5001, "a\x01b"]:
        assert correction(client, auth, job_id, 1, 0, invalid).status_code == 422
    assert correction(client, auth, job_id, 1, -1, FIXED).status_code == 422
    assert client.get(f"/jobs/{job_id}", headers=auth).json()["transcript_revision"] == 0
    with session_scope() as session:
        session.get(Job, job_id).status = "processing"
    assert correction(client, auth, job_id, 1, 0, FIXED).status_code == 409


def test_two_editors_cannot_lose_an_update(client, auth, job_id):
    start = Barrier(2)

    def save(position):
        start.wait(timeout=10)
        return correction(client, auth, job_id, position, 0, FIXED)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(save, [1, 2]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    stale = next(r for r in responses if r.status_code == 409)
    assert stale.json()["detail"]["code"] == "stale_transcript"
    latest = client.get(f"/jobs/{job_id}", headers=auth).json()
    assert latest["transcript_revision"] == 1
    assert sum(s["original_text"] is not None for s in latest["segments"]) == 1


def test_review_threshold_follows_operator_configuration(client, auth, job_id, monkeypatch):
    from sokhan.config import get_settings

    assert client.get(f"/jobs/{job_id}", headers=auth).json()["review_threshold"] == 0.9
    monkeypatch.setenv("LOW_CONFIDENCE_THRESHOLD", "0.97")
    get_settings.cache_clear()
    detail = client.get(f"/jobs/{job_id}", headers=auth).json()
    assert detail["review_threshold"] == 0.97
    # The timeline and subtitle flags use the same configured threshold.
    srt = client.get(f"/jobs/{job_id}/transcript?format=srt", headers=auth).text
    assert srt.count("⚠") == sum(
        s["confidence"] < detail["review_threshold"] for s in detail["segments"]
    )
