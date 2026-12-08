"""POST /auth/password: change the password of a signed-in web account."""

import pytest

ACCOUNT = {"email": "neda@example.com", "password": "parool-1234"}
NEW = "nieuw-wachtwoord-9"


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def account(client):
    body = client.post("/auth/register", json=ACCOUNT).json()
    client.cookies.clear()  # bearer-only unless a test opts into the cookie
    return body


def _change(client, token, current=ACCOUNT["password"], new=NEW):
    return client.post(
        "/auth/password",
        json={"current_password": current, "new_password": new},
        headers=_bearer(token),
    )


def test_password_change_rotates_the_token_and_the_password(client, account):
    response = _change(client, account["api_token"])
    assert response.status_code == 200
    fresh = response.json()["api_token"]
    assert fresh != account["api_token"]
    # every other holder of the old token is signed out ...
    assert client.get("/jobs", headers=_bearer(account["api_token"])).status_code == 401
    assert client.get("/jobs", headers=_bearer(fresh)).status_code == 200
    # ... and only the new password works from now on
    client.cookies.clear()
    assert client.post("/auth/login", json=ACCOUNT).status_code == 401
    login = client.post("/auth/login", json={"email": ACCOUNT["email"], "password": NEW})
    assert login.status_code == 200


def test_the_browser_that_changed_it_stays_signed_in(client):
    registered = client.post("/auth/register", json=ACCOUNT).json()
    payload = {"current_password": ACCOUNT["password"], "new_password": NEW}
    # cookie-authenticated: the CSRF header is mandatory
    assert client.post("/auth/password", json=payload).status_code == 403
    response = client.post(
        "/auth/password", json=payload, headers={"X-CSRF-Token": registered["csrf_token"]}
    )
    assert response.status_code == 200
    assert "sokhan_session" in response.headers["set-cookie"]
    session = client.get("/auth/session")
    assert session.status_code == 200
    assert session.json()["csrf_token"] == response.json()["csrf_token"]


def test_wrong_current_password_is_403_and_keeps_the_session(client, account):
    response = _change(client, account["api_token"], current="not-my-password")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "wrong_password"
    assert client.get("/jobs", headers=_bearer(account["api_token"])).status_code == 200


@pytest.mark.parametrize(("new", "code"), [("short", None), (ACCOUNT["password"], "same_password")])
def test_weak_or_unchanged_new_passwords_are_refused(client, account, new, code):
    response = _change(client, account["api_token"], new=new)
    assert response.status_code == 422
    if code:
        assert response.json()["detail"]["code"] == code
    assert client.get("/jobs", headers=_bearer(account["api_token"])).status_code == 200


def test_requires_a_signed_in_user(client):
    response = client.post(
        "/auth/password", json={"current_password": "x" * 8, "new_password": NEW}
    )
    assert response.status_code == 401


def test_telegram_accounts_have_no_password_to_change(client, monkeypatch):
    from sokhan.config import get_settings

    monkeypatch.setenv("BOT_API_SECRET", "bot-secret")
    get_settings.cache_clear()
    bot = client.post(
        "/auth/telegram", json={"telegram_id": 4242}, headers={"X-Bot-Secret": "bot-secret"}
    ).json()
    response = _change(client, bot["api_token"])
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "telegram_account"


@pytest.fixture()
def tight_limit(app, monkeypatch):
    from sokhan.api.routes_auth import reset_login_throttle
    from sokhan.config import get_settings

    monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
    get_settings.cache_clear()
    reset_login_throttle()


def test_current_password_guessing_is_throttled(client, tight_limit, account):
    """A stolen session must not become an unlimited password oracle."""
    token = account["api_token"]
    for _ in range(3):
        assert _change(client, token, current="guess-guess").status_code == 403
    blocked = _change(client, token)  # even the right password waits
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    # account deletion asks for the same password and shares the bucket
    deletion = client.request(
        "DELETE",
        "/account",
        json={"confirm": ACCOUNT["email"], "password": ACCOUNT["password"]},
        headers=_bearer(token),
    )
    assert deletion.status_code == 429


def test_account_deletion_password_guessing_is_throttled(client, tight_limit, account):
    token = account["api_token"]
    wrong = {"confirm": ACCOUNT["email"], "password": "guess-guess"}
    for _ in range(3):
        response = client.request("DELETE", "/account", json=wrong, headers=_bearer(token))
        assert response.status_code == 403
    response = client.request(
        "DELETE",
        "/account",
        json={"confirm": ACCOUNT["email"], "password": ACCOUNT["password"]},
        headers=_bearer(token),
    )
    assert response.status_code == 429
