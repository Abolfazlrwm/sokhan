"""GET /jobs pages newest-first with an opaque keyset cursor."""

import base64
from datetime import datetime, timedelta, timezone

import pytest
import sokhan.db as db
from sokhan.models import Job


def _seed(user_id, count, *, ties_from=None):
    """``count`` jobs a minute apart; from ``ties_from`` on they share one instant."""
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with db.session_scope() as session:
        for index in range(count):
            minute = index if ties_from is None else min(index, ties_from)
            session.add(
                Job(
                    id=f"job-{index:03d}",
                    user_id=user_id,
                    filename=f"talk-{index}.wav",
                    stored_path=f"/nonexistent/{index}.wav",
                    status="completed",
                    created_at=base + timedelta(minutes=minute),
                )
            )


def _walk(client, auth, limit):
    seen, cursor, pages = [], None, 0
    while True:
        params = {"limit": limit, **({"before": cursor} if cursor else {})}
        response = client.get("/jobs", params=params, headers=auth)
        assert response.status_code == 200
        body = response.json()
        seen.extend(item["id"] for item in body["items"])
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return seen, pages, body["total"]


def test_pages_cover_the_archive_once_in_order_even_with_ties(client, auth, seeded_user):
    _seed(seeded_user["id"], 7, ties_from=4)  # job-004..006 share one instant
    seen, pages, total = _walk(client, auth, limit=2)
    assert seen == ["job-006", "job-005", "job-004", "job-003", "job-002", "job-001", "job-000"]
    assert (pages, total) == (4, 7)


def test_a_full_last_page_still_ends_the_walk(client, auth, seeded_user):
    _seed(seeded_user["id"], 4)
    seen, pages, _ = _walk(client, auth, limit=2)
    assert len(seen) == 4 and pages == 2


def test_existing_clients_get_the_same_first_page(client, auth, seeded_user):
    _seed(seeded_user["id"], 3)
    body = client.get("/jobs", headers=auth).json()
    assert [item["id"] for item in body["items"]] == ["job-002", "job-001", "job-000"]
    assert body["next_cursor"] is None and body["total"] == 3


def test_paging_never_crosses_accounts(client, auth, seeded_user):
    _seed(seeded_user["id"], 3)
    other = client.post(
        "/auth/register", json={"email": "other@example.com", "password": "parool-9876"}
    ).json()
    headers = {"Authorization": f"Bearer {other['api_token']}"}
    first = client.get("/jobs", params={"limit": 1}, headers=auth).json()
    stolen = client.get("/jobs", params={"before": first["next_cursor"]}, headers=headers).json()
    assert stolen["items"] == [] and stolen["total"] == 0


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        "%%%not-base64%%%",
        _b64(b"no separator"),
        _b64(b"2026-12-01T00:00:00|"),
        _b64(b"yesterday|job-001"),
        _b64(b"\xff\xfe|job-001"),
        _b64(b"2026-12-01T00:00:00|" + b"x" * 65),
    ],
)
def test_malformed_cursors_are_422(client, auth, cursor):
    response = client.get("/jobs", params={"before": cursor}, headers=auth)
    assert response.status_code == 422
    assert response.json()["detail"] == "invalid cursor"
