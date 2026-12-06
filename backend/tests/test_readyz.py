"""Readiness probe (audit COR-05)."""

import sokhan.db as db
from sqlalchemy import text


def test_ready_when_database_and_storage_work(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "storage": "ok"},
    }


def test_outdated_schema_is_not_ready(client):
    with db.get_engine().begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "outdated_schema"


def test_unreachable_database_is_not_ready(client, monkeypatch):
    def broken():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(db, "get_engine", broken)
    response = client.get("/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"] == "unavailable"
    assert "refused" not in response.text


def test_broker_is_checked_when_celery_is_enabled(client, monkeypatch):
    from sokhan.api import routes_misc
    from sokhan.config import get_settings

    monkeypatch.setenv("CELERY_ENABLED", "true")
    get_settings.cache_clear()

    def no_broker():
        raise ConnectionError("redis down")

    monkeypatch.setattr(routes_misc, "_check_broker", no_broker)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["broker"] == "unavailable"


def test_healthz_stays_pure_liveness(client, monkeypatch):
    monkeypatch.setattr(db, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError()))
    assert client.get("/healthz").status_code == 200
