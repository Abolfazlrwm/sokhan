import pytest

REGISTER = {"email": "amin@example.com", "password": "parool-1234"}


def test_register_returns_token(client):
    response = client.post("/auth/register", json=REGISTER)
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == REGISTER["email"]
    assert len(body["api_token"]) >= 32


def test_register_rejects_duplicates(client):
    client.post("/auth/register", json=REGISTER)
    response = client.post("/auth/register", json=REGISTER)
    assert response.status_code == 409


def test_register_rejects_short_password(client):
    response = client.post("/auth/register", json={"email": "x@example.com", "password": "short"})
    assert response.status_code == 422


def test_register_rejects_invalid_email(client):
    response = client.post(
        "/auth/register", json={"email": "not-an-email", "password": "parool-1234"}
    )
    assert response.status_code == 422


def test_login_roundtrip(client):
    client.post("/auth/register", json=REGISTER)
    response = client.post("/auth/login", json=REGISTER)
    assert response.status_code == 200
    assert response.json()["api_token"]


def test_login_rejects_wrong_password(client):
    client.post("/auth/register", json=REGISTER)
    response = client.post(
        "/auth/login", json={"email": REGISTER["email"], "password": "wrong-pass"}
    )
    assert response.status_code == 401


def test_token_login_accepts_connect_code(client):
    token = client.post("/auth/register", json=REGISTER).json()["api_token"]
    response = client.post("/auth/token-login", json={"api_token": token})
    assert response.status_code == 200
    assert response.json()["email"] == REGISTER["email"]


def test_token_login_rejects_bad_code(client):
    response = client.post("/auth/token-login", json={"api_token": "nope"})
    assert response.status_code == 401


BOT_SECRET = "bot-shared-secret"


@pytest.fixture()
def bot_secret(monkeypatch):
    from sokhan.config import get_settings

    monkeypatch.setenv("BOT_API_SECRET", BOT_SECRET)
    get_settings.cache_clear()
    yield {"X-Bot-Secret": BOT_SECRET}
    get_settings.cache_clear()


def test_telegram_register_or_login(client, bot_secret):
    body = {"telegram_id": 12345, "username": "amin"}
    first = client.post("/auth/telegram", json=body, headers=bot_secret)
    assert first.status_code == 200
    second = client.post("/auth/telegram", json=body, headers=bot_secret)
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


def test_telegram_login_rejects_callers_without_the_bot_secret(client, bot_secret):
    body = {"telegram_id": 12345}
    missing = client.post("/auth/telegram", json=body)
    wrong = client.post("/auth/telegram", json=body, headers={"X-Bot-Secret": "guess"})
    assert missing.status_code == 403
    assert wrong.status_code == 403


def test_telegram_login_is_disabled_without_a_configured_secret(client):
    response = client.post(
        "/auth/telegram", json={"telegram_id": 12345}, headers={"X-Bot-Secret": ""}
    )
    assert response.status_code == 503


def test_jobs_require_token(client):
    response = client.get("/jobs")
    assert response.status_code == 401


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_logout_revokes_the_token(client):
    token = client.post("/auth/register", json=REGISTER).json()["api_token"]
    assert client.get("/quota", headers=_bearer(token)).status_code == 200

    response = client.post("/auth/logout", headers=_bearer(token))

    assert response.status_code == 204
    assert client.get("/quota", headers=_bearer(token)).status_code == 401
    # The revoked token is no longer a valid connect code either.
    assert client.post("/auth/token-login", json={"api_token": token}).status_code == 401


def test_logout_twice_with_the_same_token_is_rejected(client):
    token = client.post("/auth/register", json=REGISTER).json()["api_token"]
    client.post("/auth/logout", headers=_bearer(token))

    assert client.post("/auth/logout", headers=_bearer(token)).status_code == 401


def test_logout_requires_a_token(client):
    assert client.post("/auth/logout").status_code == 401


def test_signing_in_after_logout_issues_a_working_token(client):
    first = client.post("/auth/register", json=REGISTER).json()["api_token"]
    client.post("/auth/logout", headers=_bearer(first))

    second = client.post("/auth/login", json=REGISTER).json()["api_token"]

    assert second != first
    assert client.get("/quota", headers=_bearer(second)).status_code == 200


def _insert_concurrently(**fields):
    """Commit a user from another session, as a racing request would."""
    import sokhan.db as db
    from sokhan.auth import generate_token, hash_password, token_hash
    from sokhan.models import User

    with db.session_scope() as other_session:
        other_session.add(
            User(
                password_hash=hash_password("racing-pass"),
                token_hash=token_hash(generate_token()),
                **fields,
            )
        )


def test_concurrent_sign_up_with_the_same_email_is_a_conflict(client, monkeypatch):
    from sokhan.api import routes_auth

    real_hash = routes_auth.hash_password

    def hash_while_another_request_commits(password):
        # Runs between the duplicate check and the INSERT of /auth/register.
        _insert_concurrently(email=REGISTER["email"])
        return real_hash(password)

    monkeypatch.setattr(routes_auth, "hash_password", hash_while_another_request_commits)
    response = client.post("/auth/register", json=REGISTER)
    assert response.status_code == 409
    assert response.json()["detail"] == "email already registered"


def test_concurrent_first_bot_logins_resume_one_account(client, bot_secret, monkeypatch):
    from sokhan.api import routes_auth

    real_hash = routes_auth.hash_password

    def hash_while_another_request_commits(password):
        _insert_concurrently(email="tg-777@telegram.sokhan.local", telegram_id=777)
        return real_hash(password)

    monkeypatch.setattr(routes_auth, "hash_password", hash_while_another_request_commits)
    response = client.post("/auth/telegram", json={"telegram_id": 777}, headers=bot_secret)
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "tg-777@telegram.sokhan.local"
    quota = client.get("/quota", headers={"Authorization": f"Bearer {body['api_token']}"})
    assert quota.status_code == 200


def test_bot_account_emails_cannot_be_registered(client, bot_secret):
    squat = {"email": "tg-555@Telegram.Sokhan.Local", "password": "parool-1234"}
    assert client.post("/auth/register", json=squat).status_code == 422
    response = client.post("/auth/telegram", json={"telegram_id": 555}, headers=bot_secret)
    assert response.status_code == 200


@pytest.mark.parametrize("decorate", [" {} ", "{}\n", "\t{}\r\n"])
def test_a_pasted_connect_code_with_stray_whitespace_still_works(client, decorate):
    token = client.post("/auth/register", json=REGISTER).json()["api_token"]
    response = client.post("/auth/token-login", json={"api_token": decorate.format(token)})
    assert response.status_code == 200
    assert response.json()["api_token"] == token  # the canonical value


def test_an_upper_case_connect_code_still_works(client):
    token = client.post("/auth/register", json=REGISTER).json()["api_token"]
    response = client.post("/auth/token-login", json={"api_token": token.upper()})
    assert response.status_code == 200


@pytest.mark.parametrize("code", ["x" * 64, "a" * 63, "a" * 65, "abc;def", "<script>", ""])
def test_malformed_connect_codes_are_refused_without_a_cookie(client, code):
    response = client.post("/auth/token-login", json={"api_token": code})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
