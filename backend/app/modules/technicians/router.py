import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Permission
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, require_permission
from app.modules.technicians import service
from app.modules.technicians.schemas import (
    SkillsReplace,
    TechnicianAdminUpdate,
    TechnicianOut,
    TechnicianSelfUpdate,
)

admin_router = APIRouter(prefix="/tenant/technicians", tags=["technicians (tenant admin)"])
self_router = APIRouter(prefix="/technician/me", tags=["technician (self)"])

TenantAdmin = Depends(require_permission(Permission.TENANT_TECHNICIANS_MANAGE))
Technician = Depends(require_permission(Permission.TECHNICIAN_PROFILE_OWN))


def _tenant_id(principal: Principal) -> uuid.UUID:
    if principal.tenant_id is None:  # cannot happen for these roles; fail closed regardless
        raise AppError(403, "no_tenant_context", "No tenant context")
    return principal.tenant_id


@admin_router.get("", response_model=list[TechnicianOut])
def list_technicians(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> list[TechnicianOut]:
    return service.list_technicians(db, _tenant_id(principal), limit=limit, offset=offset)


@admin_router.get("/{technician_id}", response_model=TechnicianOut)
def get_technician(
    technician_id: uuid.UUID, principal: Principal = TenantAdmin, db: Session = Depends(get_db)
) -> TechnicianOut:
    return service.get_technician(db, _tenant_id(principal), technician_id)


@admin_router.patch("/{technician_id}", response_model=TechnicianOut)
def update_technician(
    technician_id: uuid.UUID,
    data: TechnicianAdminUpdate,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> TechnicianOut:
    return service.admin_update(db, _tenant_id(principal), technician_id, data)


@admin_router.put("/{technician_id}/skills", response_model=TechnicianOut)
def replace_skills(
    technician_id: uuid.UUID,
    data: SkillsReplace,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> TechnicianOut:
    return service.replace_skills(db, _tenant_id(principal), technician_id, data)


@self_router.get("", response_model=TechnicianOut)
def get_me(principal: Principal = Technician, db: Session = Depends(get_db)) -> TechnicianOut:
    return service.get_own(db, _tenant_id(principal), principal.user_id)


@self_router.patch("", response_model=TechnicianOut)
def update_me(
    data: TechnicianSelfUpdate,
    principal: Principal = Technician,
    db: Session = Depends(get_db),
) -> TechnicianOut:
    return service.update_own(db, _tenant_id(principal), principal.user_id, data)
