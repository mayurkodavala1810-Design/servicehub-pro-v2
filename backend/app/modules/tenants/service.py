"""Platform-level tenant management. Only reachable by PLATFORM_ADMIN (see router)."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Role
from app.modules.auth.service import add_user
from app.modules.tenants.models import Tenant, TenantMembership
from app.modules.tenants.schemas import TenantCreate, TenantUpdate


def create_tenant(db: Session, data: TenantCreate) -> Tenant:
    """Create the company, its first admin user and the membership in ONE transaction."""
    tenant = Tenant(name=data.name, slug=data.slug)
    db.add(tenant)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "slug_taken", "A tenant with this slug already exists") from None

    admin = add_user(
        db,
        email=data.admin_email,
        password=data.admin_password,
        full_name=data.admin_full_name,
    )
    db.add(TenantMembership(user_id=admin.id, tenant_id=tenant.id, role=Role.TENANT_ADMIN.value))
    db.commit()
    return tenant


def list_tenants(db: Session, *, limit: int, offset: int) -> list[Tenant]:
    return list(
        db.execute(
            select(Tenant).order_by(Tenant.created_at, Tenant.id).limit(limit).offset(offset)
        )
        .scalars()
        .all()
    )


def get_tenant(db: Session, tenant_id: uuid.UUID) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise AppError(404, "tenant_not_found", "Tenant not found")
    return tenant


def update_tenant(db: Session, tenant_id: uuid.UUID, data: TenantUpdate) -> Tenant:
    tenant = get_tenant(db, tenant_id)
    if data.name is not None:
        tenant.name = data.name.strip()
    if data.status is not None:
        tenant.status = data.status
    db.commit()
    return tenant
