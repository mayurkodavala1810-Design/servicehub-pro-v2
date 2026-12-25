"""Password hashing (Argon2id) and token helpers. Nothing here logs secrets."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

JWT_ALGORITHM = "HS256"  # fixed on purpose; never read from the token header
JWT_ISSUER = "servicehub-pro"

# argon2-cffi's default PasswordHasher is Argon2id.
_hasher = PasswordHasher()
# Verified against when the email is unknown, so unknown and wrong-password logins cost the same.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


class TokenError(Exception):
    """The token is missing, malformed, expired, or not signed by us."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; PostgreSQL returns aware ones. Normalize to aware UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def create_access_token(*, user_id: uuid.UUID, role: str, tenant_id: uuid.UUID | None) -> str:
    settings = get_settings()
    now = utcnow()
    claims: dict[str, object] = {
        "iss": JWT_ISSUER,
        "sub": str(user_id),
        "role": role,
        "typ": "access",
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    if tenant_id is not None:
        claims["tid"] = str(tenant_id)
    return jwt.encode(claims, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, object]:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError("invalid token") from exc
    if claims.get("typ") != "access":
        raise TokenError("wrong token type")
    return claims


def new_refresh_token() -> str:
    """Opaque random token. Only its SHA-256 hash is stored."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
