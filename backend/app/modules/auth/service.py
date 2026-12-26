"""Authentication business rules. Routers stay thin; all decisions live here."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import Role
from app.core.security import (
    as_utc,
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    utcnow,
    verify_dummy_password,
    verify_password,
)
from app.db.rls import set_rls_context
from app.modules.auth.models import RefreshToken
from app.modules.auth.schemas import LoginRequest, RegisterRequest, TokenResponse
from app.modules.tenants.models import TENANT_STATUS_ACTIVE, Tenant, TenantMembership
from app.modules.users.models import User


class AuthError(AppError):
    """Kept as a distinct type so callers can tell authentication failures apart."""


INVALID_CREDENTIALS = AuthError(401, "invalid_credentials", "Invalid email or password")
INVALID_REFRESH = AuthError(401, "invalid_refresh_token", "Invalid or expired refresh token")


@dataclass(frozen=True)
class Context:
    role: Role
    tenant_id: uuid.UUID | None


def normalize_email(email: str) -> str:
    return email.strip().lower()


def add_user(
    db: Session, *, email: str, password: str, full_name: str, platform_admin: bool = False
) -> User:
    """Insert a user and flush (not commit), so callers can add related rows atomically."""
    user = User(
        email=normalize_email(email),
        password_hash=hash_password(password),
        full_name=full_name,
        is_platform_admin=platform_admin,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AuthError(409, "email_taken", "An account with this email already exists") from None
    return user


def register_customer(db: Session, data: RegisterRequest) -> User:
    user = add_user(db, email=data.email, password=data.password, full_name=data.full_name)
    db.commit()
    return user


def resolve_context(
    db: Session, user: User, requested_tenant_id: uuid.UUID | None
) -> Context | None:
    """Work out role + tenant from the database. Returns None if the request is not allowed.

    The client's tenant_id only selects among the user's own active memberships.
    """
    if user.is_platform_admin:
        return Context(Role.PLATFORM_ADMIN, None)

    rows = (
        db.execute(
            select(TenantMembership)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(
                TenantMembership.user_id == user.id,
                TenantMembership.is_active.is_(True),
                Tenant.status == TENANT_STATUS_ACTIVE,
            )
        )
        .scalars()
        .all()
    )

    if requested_tenant_id is not None:
        for membership in rows:
            if membership.tenant_id == requested_tenant_id:
                return Context(Role(membership.role), membership.tenant_id)
        return None
    if not rows:
        return Context(Role.CUSTOMER, None)
    if len(rows) == 1:
        return Context(Role(rows[0].role), rows[0].tenant_id)
    raise AuthError(409, "tenant_selection_required", "Specify tenant_id: you belong to several")


def _issue_tokens(
    db: Session, user: User, context: Context, family_id: uuid.UUID | None = None
) -> TokenResponse:
    settings = get_settings()
    refresh = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            family_id=family_id or uuid.uuid4(),
            tenant_id=context.tenant_id,
            token_hash=hash_refresh_token(refresh),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        )
    )
    db.commit()
    access = create_access_token(
        user_id=user.id, role=context.role.value, tenant_id=context.tenant_id
    )
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_minutes * 60,
    )


def login(db: Session, data: LoginRequest) -> TokenResponse:
    user = db.execute(
        select(User).where(User.email == normalize_email(data.email))
    ).scalar_one_or_none()
    if user is None:
        verify_dummy_password(data.password)
        raise INVALID_CREDENTIALS
    if not verify_password(data.password, user.password_hash) or not user.is_active:
        raise INVALID_CREDENTIALS

    # Credentials verified: let row-level security show this user their own memberships.
    set_rls_context(db, user_id=user.id)
    context = resolve_context(db, user, data.tenant_id)
    if context is None:
        raise AuthError(403, "not_a_member", "You do not have access to that tenant")
    return _issue_tokens(db, user, context)


def _revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()


def refresh(db: Session, refresh_token: str) -> TokenResponse:
    row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
    ).scalar_one_or_none()
    if row is None:
        raise INVALID_REFRESH

    if row.revoked_at is not None:
        # A rotated-out token came back: assume theft and kill the whole family.
        _revoke_family(db, row.family_id)
        raise INVALID_REFRESH
    if as_utc(row.expires_at) <= utcnow():
        raise INVALID_REFRESH

    set_rls_context(db, user_id=row.user_id)
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        _revoke_family(db, row.family_id)
        raise INVALID_REFRESH
    # Re-check that the tenant context is still allowed (membership/tenant may have been disabled).
    context = resolve_context(db, user, row.tenant_id)
    if context is None:
        _revoke_family(db, row.family_id)
        raise INVALID_REFRESH

    row.revoked_at = utcnow()  # rotate: this token is single-use
    return _issue_tokens(db, user, context, family_id=row.family_id)


def logout(db: Session, refresh_token: str) -> None:
    """Idempotent: unknown tokens are ignored."""
    row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
    ).scalar_one_or_none()
    if row is not None:
        _revoke_family(db, row.family_id)
