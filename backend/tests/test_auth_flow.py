import pytest
from sqlalchemy import select

from app.modules.auth.models import RefreshToken
from app.modules.users.models import User
from tests.helpers import PASSWORD, auth_header, login, make_user

REGISTER = {"email": "New.User@Example.com", "password": PASSWORD, "full_name": "New User"}


@pytest.fixture
def db(sqlite_session_factory):
    session = sqlite_session_factory()
    yield session
    session.close()


def test_register_creates_customer_and_never_returns_password(client, db):
    response = client.post("/api/v1/auth/register", json=REGISTER)
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.user@example.com"
    assert body["role"] == "CUSTOMER"
    assert "password" not in response.text and "hash" not in response.text
    stored = db.execute(select(User)).scalar_one()
    assert stored.password_hash.startswith("$argon2id$")
    assert PASSWORD not in stored.password_hash


def test_register_ignores_attempts_to_choose_a_role(client, db):
    payload = {**REGISTER, "role": "PLATFORM_ADMIN", "is_platform_admin": True}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    user = db.execute(select(User)).scalar_one()
    assert user.is_platform_admin is False


def test_register_duplicate_email_is_case_insensitive(client):
    assert client.post("/api/v1/auth/register", json=REGISTER).status_code == 201
    again = client.post("/api/v1/auth/register", json={**REGISTER, "email": "NEW.user@example.com"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "email_taken"


def test_register_rejects_short_password_without_echoing_it(client):
    response = client.post("/api/v1/auth/register", json={**REGISTER, "password": "short-pw"})
    assert response.status_code == 422
    assert "short-pw" not in response.text


def test_login_and_me(client):
    client.post("/api/v1/auth/register", json=REGISTER)
    response = login(client, "new.user@example.com")
    assert response.status_code == 200
    tokens = response.json()
    assert tokens["token_type"] == "bearer"
    me = client.get("/api/v1/auth/me", headers=auth_header(tokens))
    assert me.status_code == 200
    assert me.json()["role"] == "CUSTOMER"
    assert me.json()["tenant_id"] is None


def test_login_uses_the_same_error_for_unknown_email_and_wrong_password(client):
    client.post("/api/v1/auth/register", json=REGISTER)
    wrong = login(client, "new.user@example.com", password="wrong-password-123")
    unknown = login(client, "nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"]


def test_inactive_user_cannot_log_in(client, db):
    make_user(db, "off@example.com", active=False)
    assert login(client, "off@example.com").status_code == 401


def test_refresh_rotates_and_old_token_is_dead(client):
    client.post("/api/v1/auth/register", json=REGISTER)
    first = login(client, "new.user@example.com").json()
    second = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    assert second.json()["refresh_token"] != first["refresh_token"]
    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert reuse.status_code == 401


def test_reusing_a_rotated_token_revokes_the_whole_family(client):
    client.post("/api/v1/auth/register", json=REGISTER)
    first = login(client, "new.user@example.com").json()
    second = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    ).json()
    client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})  # replay
    after = client.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert after.status_code == 401


def test_expired_refresh_token_is_rejected(client, db):
    client.post("/api/v1/auth/register", json=REGISTER)
    tokens = login(client, "new.user@example.com").json()
    row = db.execute(select(RefreshToken)).scalar_one()
    row.expires_at = row.expires_at.replace(year=2000)
    db.commit()
    response = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 401


def test_refresh_tokens_are_stored_hashed(client, db):
    client.post("/api/v1/auth/register", json=REGISTER)
    tokens = login(client, "new.user@example.com").json()
    row = db.execute(select(RefreshToken)).scalar_one()
    assert row.token_hash != tokens["refresh_token"]
    assert len(row.token_hash) == 64


def test_logout_revokes_and_is_idempotent(client):
    client.post("/api/v1/auth/register", json=REGISTER)
    tokens = login(client, "new.user@example.com").json()
    body = {"refresh_token": tokens["refresh_token"]}
    assert client.post("/api/v1/auth/logout", json=body).status_code == 204
    assert client.post("/api/v1/auth/logout", json=body).status_code == 204
    assert client.post("/api/v1/auth/refresh", json=body).status_code == 401


def test_deactivated_user_loses_access_immediately(client, db):
    client.post("/api/v1/auth/register", json=REGISTER)
    tokens = login(client, "new.user@example.com").json()
    user = db.execute(select(User)).scalar_one()
    user.is_active = False
    db.commit()
    assert client.get("/api/v1/auth/me", headers=auth_header(tokens)).status_code == 401
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 401
