"""FastAPI dependencies: who is calling, and are they allowed."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission, Role, has_permission
from app.core.security import TokenError, decode_access_token
from app.db.rls import set_rls_context
from app.db.session import get_db
from app.modules.tenants.models import TENANT_STATUS_ACTIVE, Tenant, TenantMembership
from app.modules.users.models import User

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    """The verified caller. tenant_id comes from the database, never from the client."""

    user_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    tenant_id: uuid.UUID | None


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if credentials is None:
        raise _unauthorized()
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(claims["sub"]))
        role = Role(str(claims["role"]))
        tenant_id = uuid.UUID(str(claims["tid"])) if "tid" in claims else None
    except (TokenError, ValueError, KeyError):
        raise _unauthorized() from None

    # The token is only a hint: re-verify against the database on every request, so disabling a
    # user or membership takes effect immediately. Until verified, grant row-level security only
    # "my own rows" visibility (enough to look up this user's memberships).
    set_rls_context(db, user_id=user_id)
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized()

    if role is Role.PLATFORM_ADMIN:
        if not user.is_platform_admin or tenant_id is not None:
            raise _unauthorized()
    elif role is Role.CUSTOMER:
        if tenant_id is not None:
            raise _unauthorized()
    else:
        if tenant_id is None:
            raise _unauthorized()
        membership = db.execute(
            select(TenantMembership)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(
                TenantMembership.user_id == user.id,
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.role == role.value,
                TenantMembership.is_active.is_(True),
                Tenant.status == TENANT_STATUS_ACTIVE,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise _unauthorized()

    # Verified: from here on, every query on this session is confined to this tenant (or platform).
    set_rls_context(
        db,
        user_id=user.id,
        tenant_id=tenant_id,
        platform=role is Role.PLATFORM_ADMIN,
        role=role.value,
    )
    return Principal(user.id, user.email, user.full_name, role, tenant_id)


def require_permission(permission: Permission) -> Callable[[Principal], Principal]:
    def checker(principal: Principal = Depends(get_principal)) -> Principal:
        if not has_permission(principal.role, permission):
            raise HTTPException(status_code=403, detail="Permission denied")
        return principal

    return checker
