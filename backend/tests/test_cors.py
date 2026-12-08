"""CORS for a dashboard served from another origin (NEXT_PUBLIC_API_BASE)."""


def test_allowed_origin_can_read_retry_after_and_request_id(client):
    response = client.get("/healthz", headers={"Origin": "http://localhost:3000"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["access-control-allow-credentials"] == "true"
    exposed = {
        h.strip().lower() for h in response.headers["access-control-expose-headers"].split(",")
    }
    # Retry-After: how long a login lockout (429) or a queue outage (503)
    # lasts; without exposure a cross-origin dashboard cannot say so.
    assert {"retry-after", "x-request-id"} <= exposed


def test_unknown_origin_gets_no_cors_grant(client):
    response = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
