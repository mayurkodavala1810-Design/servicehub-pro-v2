"""Staff (technician / tenant-admin) management inside the caller's own tenant.

Every query filters by the caller's tenant in code AND is confined by row-level security.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Role
from app.modules.auth.dependencies import Principal
from app.modules.auth.service import add_user
from app.modules.members.schemas import MemberCreate, MemberOut, MemberUpdate
from app.modules.technicians.models import Technician
from app.modules.tenants.models import TenantMembership
from app.modules.users.models import User


def _out(membership: TenantMembership, user: User) -> MemberOut:
    return MemberOut(
        id=membership.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,
        is_active=membership.is_active,
    )


def create_member(db: Session, principal: Principal, data: MemberCreate) -> MemberOut:
    if principal.tenant_id is None:  # cannot happen for TENANT_ADMIN; fail closed regardless
        raise AppError(403, "no_tenant_context", "No tenant context")
    user = add_user(db, email=data.email, password=data.password, full_name=data.full_name)
    membership = TenantMembership(user_id=user.id, tenant_id=principal.tenant_id, role=data.role)
    db.add(membership)
    if data.role == Role.TECHNICIAN:
        db.flush()
        db.add(Technician(tenant_id=principal.tenant_id, user_id=user.id))
    db.commit()
    return _out(membership, user)


def list_members(db: Session, principal: Principal, *, limit: int, offset: int) -> list[MemberOut]:
    rows = db.execute(
        select(TenantMembership, User)
        .join(User, User.id == TenantMembership.user_id)
        .where(TenantMembership.tenant_id == principal.tenant_id)
        .order_by(TenantMembership.created_at, TenantMembership.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return [_out(m, u) for m, u in rows]


def update_member(
    db: Session, principal: Principal, membership_id: uuid.UUID, data: MemberUpdate
) -> MemberOut:
    row = db.execute(
        select(TenantMembership, User)
        .join(User, User.id == TenantMembership.user_id)
        .where(
            TenantMembership.id == membership_id,
            TenantMembership.tenant_id == principal.tenant_id,
        )
    ).first()
    if row is None:
        # Same answer whether it does not exist or belongs to another tenant: no existence leak.
        raise AppError(404, "member_not_found", "Member not found")
    membership, user = row
    if membership.user_id == principal.user_id and not data.is_active:
        raise AppError(409, "cannot_deactivate_self", "You cannot deactivate your own membership")
    membership.is_active = data.is_active
    db.commit()
    return _out(membership, user)
