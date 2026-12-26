import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, require_permission
from app.modules.tenants import service
from app.modules.tenants.schemas import TenantCreate, TenantOut, TenantUpdate

router = APIRouter(prefix="/tenants", tags=["tenants (platform admin)"])

PlatformAdmin = Depends(require_permission(Permission.PLATFORM_TENANTS_MANAGE))


@router.post("", response_model=TenantOut, status_code=201)
def create_tenant(
    data: TenantCreate, _: Principal = PlatformAdmin, db: Session = Depends(get_db)
) -> TenantOut:
    return TenantOut.model_validate(service.create_tenant(db, data))


@router.get("", response_model=list[TenantOut])
def list_tenants(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    _: Principal = PlatformAdmin,
    db: Session = Depends(get_db),
) -> list[TenantOut]:
    return [
        TenantOut.model_validate(t) for t in service.list_tenants(db, limit=limit, offset=offset)
    ]


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(
    tenant_id: uuid.UUID, _: Principal = PlatformAdmin, db: Session = Depends(get_db)
) -> TenantOut:
    return TenantOut.model_validate(service.get_tenant(db, tenant_id))


@router.patch("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: uuid.UUID,
    data: TenantUpdate,
    _: Principal = PlatformAdmin,
    db: Session = Depends(get_db),
) -> TenantOut:
    return TenantOut.model_validate(service.update_tenant(db, tenant_id, data))
