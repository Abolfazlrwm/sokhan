"""Request ids, structured logs and Prometheus metrics."""

import json
import logging

import pytest
from fastapi.testclient import TestClient
from sokhan.observability import JsonFormatter, RequestIdFilter, configure_logging


def test_request_id_is_generated_and_echoed(client):
    response = client.get("/healthz")
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32


def test_safe_caller_request_id_is_kept(client):
    response = client.get("/healthz", headers={"X-Request-ID": "trace-42.a:b"})
    assert response.headers["X-Request-ID"] == "trace-42.a:b"


@pytest.mark.parametrize("bad", ["x" * 65, "a b", "inject\r\nheader", "<script>"])
def test_unsafe_request_ids_are_replaced(client, bad):
    response = client.get("/healthz", headers={"X-Request-ID": bad})
    assert response.headers["X-Request-ID"] != bad


def test_error_responses_carry_the_request_id(client):
    response = client.get("/jobs/unknown")
    assert response.status_code == 401
    assert response.headers.get("X-Request-ID")


def test_json_formatter_emits_one_object_with_extras():
    record = logging.LogRecord("sokhan.x", logging.WARNING, __file__, 1, "job %s", ("j1",), None)
    record.request_id = "req-1"
    record.job_id = "j1"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "job j1"
    assert payload["level"] == "WARNING"
    assert payload["request_id"] == "req-1"
    assert payload["job_id"] == "j1"


def test_configure_logging_is_idempotent():
    configure_logging("INFO", "json")
    configure_logging("DEBUG", "json")
    logger = logging.getLogger("sokhan")
    marked = [h for h in logger.handlers if getattr(h, "_sokhan_handler", False)]
    assert len(marked) == 1
    assert isinstance(marked[0].formatter, JsonFormatter)
    assert any(isinstance(f, RequestIdFilter) for f in marked[0].filters)
    configure_logging("INFO", "text")


def test_access_log_records_request_id_and_route(app_factory, caplog):
    app = app_factory(ACCESS_LOG="true")
    with TestClient(app) as client, caplog.at_level(logging.INFO, logger="sokhan.access"):
        logging.getLogger("sokhan").propagate = True  # let caplog see the records
        client.get("/healthz", headers={"X-Request-ID": "abc123"})
    records = [r for r in caplog.records if r.name == "sokhan.access"]
    assert records and records[-1].http_route == "/healthz"
    assert records[-1].http_status == 200
    assert records[-1].request_id == "abc123"


def test_metrics_are_off_by_default(client):
    assert client.get("/metrics").status_code == 404


def test_metrics_expose_route_templates_and_db_series(app_factory, auth_headers_for):
    app = app_factory(METRICS_ENABLED="true")
    with TestClient(app) as client:
        headers = auth_headers_for(client)
        client.get("/jobs/3f2a9c4e-1b7d-4e0a-9c55-2d7f1e0b8a61", headers=headers)
        body = client.get("/metrics").text
    assert 'route="/jobs/{job_id}"' in body
    assert "3f2a9c4e" not in body  # raw ids never become label values
    assert 'sokhan_jobs{status="queued"} 0.0' in body
    assert "sokhan_users 1.0" in body
    assert "sokhan_build_info{" in body
    assert "sokhan_queue_oldest_job_age_seconds 0.0" in body


def test_metrics_token_is_enforced(app_factory):
    app = app_factory(METRICS_ENABLED="true", METRICS_TOKEN="s3cret")
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
        ok = client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/plain")


def test_queue_age_counts_from_when_the_job_was_queued(app, seeded_user):
    """A retried week-old job has waited a minute, not a week (false 'worker down' alerts)."""
    from datetime import timedelta

    import sokhan.db as db
    from sokhan.models import Job, utcnow
    from sokhan.observability import DatabaseCollector

    def oldest_age():
        families = {family.name: family for family in DatabaseCollector().collect()}
        return families["sokhan_queue_oldest_job_age_seconds"].samples[0].value

    week_ago = utcnow() - timedelta(days=7)
    with db.session_scope() as session:
        session.add(
            Job(
                id="retried",
                user_id=seeded_user["id"],
                filename="a.wav",
                stored_path="a.wav",
                status="queued",
                created_at=week_ago,
                queued_at=utcnow() - timedelta(seconds=60),
            )
        )
    assert 30 < oldest_age() < 600
    with db.session_scope() as session:
        # A row from before migration 0009 still falls back to created_at.
        session.get(Job, "retried").queued_at = None
    assert oldest_age() > 6 * 24 * 3600
