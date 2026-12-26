"""Customer addresses. Owned by the user; the database lets only that user see the rows."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.addresses.models import Address
from app.modules.addresses.schemas import AddressCreate

MAX_ADDRESSES_PER_USER = 10


def create_address(db: Session, user_id: uuid.UUID, data: AddressCreate) -> Address:
    count = db.execute(
        select(func.count()).select_from(Address).where(Address.user_id == user_id)
    ).scalar_one()
    if count >= MAX_ADDRESSES_PER_USER:
        raise AppError(409, "address_limit_reached", "Address limit reached")
    row = Address(user_id=user_id, **data.model_dump())
    db.add(row)
    db.commit()
    return row


def list_addresses(db: Session, user_id: uuid.UUID) -> list[Address]:
    return list(
        db.execute(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.created_at, Address.id)
        ).scalars()
    )


def delete_address(db: Session, user_id: uuid.UUID, address_id: uuid.UUID) -> None:
    row = db.execute(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "address_not_found", "Address not found")
    db.delete(row)
    db.commit()
