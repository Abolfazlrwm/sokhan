"""Every API response carries cache and sniffing protection."""

import pytest
from sokhan.api.security_headers import DEFAULT_HEADERS

EXPECTED = {name.decode(): value.decode() for name, value in DEFAULT_HEADERS}


def _assert_protected(response):
    for name, value in EXPECTED.items():
        assert response.headers.get(name) == value, (name, str(response.request.url))


def test_tokens_and_account_data_are_never_cached(
    client, auth, wav_bytes, fake_engine, wait_for_job
):
    signed_up = client.post(
        "/auth/register", json={"email": "h@example.com", "password": "parool-1234"}
    )
    _assert_protected(signed_up)  # the body carries the bearer token
    created = client.post("/jobs", headers=auth, files={"file": ("a.wav", wav_bytes, "audio/wav")})
    job = wait_for_job(client, auth, created.json()["id"])
    for response in (
        client.get(f"/jobs/{job['id']}", headers=auth),
        client.get(f"/jobs/{job['id']}/transcript?format=txt", headers=auth),
        client.get(f"/jobs/{job['id']}/transcript?format=docx", headers=auth),
        client.get("/account/export", headers=auth),
        client.get("/quota", headers=auth),
        client.get("/jobs", headers=auth),
    ):
        assert response.status_code == 200
        _assert_protected(response)


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/jobs", 401),
        ("GET", "/jobs/missing", 401),
        ("POST", "/auth/login", 422),
        ("GET", "/healthz", 200),
        ("GET", "/nowhere", 404),
    ],
)
def test_errors_and_public_endpoints_are_protected_too(client, method, path, status):
    response = client.request(method, path)
    assert response.status_code == status
    _assert_protected(response)


def test_a_route_can_still_choose_its_own_cache_policy():
    import asyncio

    from sokhan.api.security_headers import SecurityHeadersMiddleware

    sent = []

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"cache-control", b"public, max-age=60")],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    asyncio.run(SecurityHeadersMiddleware(app)({"type": "http"}, receive, send))
    headers = dict(sent[0]["headers"])
    assert headers[b"cache-control"] == b"public, max-age=60"
    assert headers[b"x-content-type-options"] == b"nosniff"


def test_api_docs_still_load(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
