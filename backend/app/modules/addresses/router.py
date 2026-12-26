import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.db.session import get_db
from app.modules.addresses import service
from app.modules.addresses.schemas import AddressCreate, AddressOut
from app.modules.auth.dependencies import Principal, require_permission

router = APIRouter(prefix="/addresses", tags=["addresses (customer)"])

Customer = Depends(require_permission(Permission.ADDRESSES_MANAGE_OWN))


@router.post("", response_model=AddressOut, status_code=201)
def create_address(
    data: AddressCreate, principal: Principal = Customer, db: Session = Depends(get_db)
) -> AddressOut:
    return AddressOut.model_validate(service.create_address(db, principal.user_id, data))


@router.get("", response_model=list[AddressOut])
def list_addresses(
    principal: Principal = Customer, db: Session = Depends(get_db)
) -> list[AddressOut]:
    return [AddressOut.model_validate(a) for a in service.list_addresses(db, principal.user_id)]


@router.delete("/{address_id}", status_code=204)
def delete_address(
    address_id: uuid.UUID, principal: Principal = Customer, db: Session = Depends(get_db)
) -> Response:
    service.delete_address(db, principal.user_id, address_id)
    return Response(status_code=204)
