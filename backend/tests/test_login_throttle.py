import pytest
from sokhan.core.throttle import FailureThrottle

REGISTER = {"email": "amin@example.com", "password": "parool-1234"}
WRONG = {"email": REGISTER["email"], "password": "wrong-pass"}


@pytest.fixture()
def tight_login_limit(app, monkeypatch):
    from sokhan.api.routes_auth import reset_login_throttle
    from sokhan.config import get_settings

    monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
    get_settings.cache_clear()
    reset_login_throttle()


def test_login_is_throttled_after_repeated_failures(client, tight_login_limit):
    client.post("/auth/register", json=REGISTER)
    for _ in range(3):
        assert client.post("/auth/login", json=WRONG).status_code == 401

    blocked = client.post("/auth/login", json=REGISTER)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_successful_login_clears_the_failure_count(client, tight_login_limit):
    client.post("/auth/register", json=REGISTER)
    for _ in range(2):
        client.post("/auth/login", json=WRONG)
    assert client.post("/auth/login", json=REGISTER).status_code == 200
    for _ in range(2):
        assert client.post("/auth/login", json=WRONG).status_code == 401


def test_other_accounts_are_not_locked_out(client, tight_login_limit):
    client.post("/auth/register", json=REGISTER)
    other = {"email": "sara@example.org", "password": "parool-5678"}
    client.post("/auth/register", json=other)
    for _ in range(3):
        client.post("/auth/login", json=WRONG)
    assert client.post("/auth/login", json=other).status_code == 200


def test_throttle_window_slides():
    now = [1000.0]
    throttle = FailureThrottle(max_failures=2, window_seconds=60, clock=lambda: now[0])
    throttle.record_failure("k")
    throttle.record_failure("k")
    assert throttle.retry_after("k") == 60
    now[0] += 30
    assert throttle.retry_after("k") == 30
    now[0] += 30
    assert throttle.retry_after("k") == 0


# --- SEC-08: device cookies ------------------------------------------------


def test_attacker_cannot_lock_out_a_known_device(app, tight_login_limit):
    """Failures from cookie-less clients never block a trusted browser."""
    from fastapi.testclient import TestClient

    with TestClient(app) as user_browser, TestClient(app) as attacker:
        user_browser.post("/auth/register", json=REGISTER)
        assert "sokhan_device" in user_browser.cookies
        for _ in range(5):
            attacker.post("/auth/login", json=WRONG)
        assert attacker.post("/auth/login", json=REGISTER).status_code == 429
        assert user_browser.post("/auth/login", json=REGISTER).status_code == 200


def test_forged_device_cookie_is_treated_as_untrusted(app, tight_login_limit):
    from fastapi.testclient import TestClient

    with TestClient(app) as setup, TestClient(app) as attacker:
        setup.post("/auth/register", json=REGISTER)
        attacker.cookies.set("sokhan_device", "abc.0123456789abcdef")
        for _ in range(3):
            attacker.post("/auth/login", json=WRONG)
        assert attacker.post("/auth/login", json=REGISTER).status_code == 429


def test_rotating_the_device_secret_revokes_device_cookies(
    app, client, tight_login_limit, monkeypatch
):
    """Cookies are signed with a server key; a new key voids them all."""
    from sokhan.api import routes_auth
    from sokhan.config import get_settings

    client.post("/auth/register", json=REGISTER)
    monkeypatch.setenv("DEVICE_COOKIE_SECRET", "rotated-secret")
    get_settings.cache_clear()
    for _ in range(3):
        client.post("/auth/login", json=WRONG)
    assert client.post("/auth/login", json=REGISTER).status_code == 429
    assert routes_auth._device_key() == b"rotated-secret"


def test_device_cookie_never_echoes_request_input(app, client, tight_login_limit):
    client.post("/auth/register", json=REGISTER)
    client.cookies.set("sokhan_device", "evil;path=/.abc")
    response = client.post("/auth/login", json=REGISTER)
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith("sokhan_device=")
    )
    assert "evil" not in cookie


def test_unknown_email_costs_a_password_hash(client, monkeypatch):
    """No fast path for unknown accounts that response timing could reveal."""
    from sokhan.api import routes_auth

    calls = []
    real = routes_auth.verify_password

    def spy(password, stored):
        calls.append(stored)
        return real(password, stored)

    monkeypatch.setattr(routes_auth, "verify_password", spy)
    response = client.post("/auth/login", json={"email": "nobody@example.com", "password": "x" * 8})
    assert response.status_code == 401
    assert calls == [routes_auth._DUMMY_PASSWORD_HASH]
