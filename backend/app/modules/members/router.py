import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, require_permission
from app.modules.members import service
from app.modules.members.schemas import MemberCreate, MemberOut, MemberUpdate

router = APIRouter(prefix="/tenant/members", tags=["tenant staff (tenant admin)"])

TenantAdmin = Depends(require_permission(Permission.TENANT_USERS_MANAGE))


@router.post("", response_model=MemberOut, status_code=201)
def create_member(
    data: MemberCreate, principal: Principal = TenantAdmin, db: Session = Depends(get_db)
) -> MemberOut:
    return service.create_member(db, principal, data)


@router.get("", response_model=list[MemberOut])
def list_members(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> list[MemberOut]:
    return service.list_members(db, principal, limit=limit, offset=offset)


@router.patch("/{membership_id}", response_model=MemberOut)
def update_member(
    membership_id: uuid.UUID,
    data: MemberUpdate,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> MemberOut:
    return service.update_member(db, principal, membership_id, data)
