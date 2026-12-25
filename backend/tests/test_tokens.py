import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password

USER_ID = uuid.uuid4()


def _claims(**overrides):
    now = datetime.now(UTC)
    base = {
        "iss": "servicehub-pro",
        "sub": str(USER_ID),
        "role": "CUSTOMER",
        "typ": "access",
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    return {**base, **overrides}


def _me(client, token):
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_password_hash_roundtrip_and_wrong_password():
    hashed = hash_password("a-long-password-1")
    assert hashed.startswith("$argon2id$")
    assert verify_password("a-long-password-1", hashed)
    assert not verify_password("another-password", hashed)
    assert not verify_password("a-long-password-1", "not-a-valid-hash")


def test_missing_and_garbage_tokens_are_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _me(client, "garbage").status_code == 401


def test_token_signed_with_wrong_secret_is_rejected(client):
    forged = jwt.encode(_claims(), "x" * 40, algorithm="HS256")
    assert _me(client, forged).status_code == 401


def test_expired_token_is_rejected(client):
    secret = get_settings().jwt_secret
    old = datetime.now(UTC) - timedelta(hours=1)
    expired = jwt.encode(
        _claims(iat=old, exp=old + timedelta(minutes=1)), secret, algorithm="HS256"
    )
    assert _me(client, expired).status_code == 401


def test_alg_none_token_is_rejected(client):
    unsigned = jwt.encode(_claims(), key=None, algorithm="none")
    assert _me(client, unsigned).status_code == 401


def test_wrong_issuer_and_wrong_type_are_rejected(client):
    secret = get_settings().jwt_secret
    assert (
        _me(client, jwt.encode(_claims(iss="someone-else"), secret, algorithm="HS256")).status_code
        == 401
    )
    assert (
        _me(client, jwt.encode(_claims(typ="refresh"), secret, algorithm="HS256")).status_code
        == 401
    )


def test_valid_signature_for_unknown_user_is_rejected(client):
    token = create_access_token(user_id=uuid.uuid4(), role="CUSTOMER", tenant_id=None)
    assert _me(client, token).status_code == 401
