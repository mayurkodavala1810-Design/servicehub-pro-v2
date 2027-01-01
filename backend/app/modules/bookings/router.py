import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Permission
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, require_permission
from app.modules.bookings import service
from app.modules.bookings.schemas import (
    AdminBookingOut,
    AssignTechnician,
    BookingCreate,
    BookingOut,
    JobOut,
    Reason,
)
from app.modules.bookings.state_machine import BookingStatus

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
StatusFilter = Annotated[BookingStatus | None, Query()]

customer_router = APIRouter(prefix="/bookings", tags=["bookings (customer)"])
admin_router = APIRouter(prefix="/tenant/bookings", tags=["bookings (tenant admin)"])
technician_router = APIRouter(prefix="/technician/jobs", tags=["jobs (technician)"])

Create = Depends(require_permission(Permission.BOOKINGS_CREATE))
ReadOwn = Depends(require_permission(Permission.BOOKINGS_READ_OWN))
CancelOwn = Depends(require_permission(Permission.BOOKINGS_CANCEL_OWN))
Manage = Depends(require_permission(Permission.TENANT_BOOKINGS_MANAGE))
JobsRead = Depends(require_permission(Permission.JOBS_READ_ASSIGNED))
JobsWrite = Depends(require_permission(Permission.JOBS_UPDATE_ASSIGNED))


def _status(value: BookingStatus | None) -> str | None:
    return value.value if value else None


# ----------------------------------- customer ---------------------------------------------------


@customer_router.post("", response_model=BookingOut, status_code=201)
def create_booking(
    data: BookingCreate, principal: Principal = Create, db: Session = Depends(get_db)
) -> BookingOut:
    return service.create_booking(db, principal, data)


@customer_router.get("", response_model=list[BookingOut])
def list_bookings(
    status: StatusFilter = None,
    limit: Limit = 50,
    offset: Offset = 0,
    principal: Principal = ReadOwn,
    db: Session = Depends(get_db),
) -> list[BookingOut]:
    return service.list_own(db, principal, status=_status(status), limit=limit, offset=offset)


@customer_router.get("/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: uuid.UUID, principal: Principal = ReadOwn, db: Session = Depends(get_db)
) -> BookingOut:
    return service.get_own(db, principal, booking_id)


@customer_router.post("/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: uuid.UUID,
    data: Reason | None = None,
    principal: Principal = CancelOwn,
    db: Session = Depends(get_db),
) -> BookingOut:
    return service.cancel_own(db, principal, booking_id, data.reason if data else None)


# ----------------------------------- tenant admin -----------------------------------------------


def _tenant(principal: Principal) -> None:
    if principal.tenant_id is None:  # cannot happen for these roles; fail closed regardless
        raise AppError(403, "no_tenant_context", "No tenant context")


@admin_router.get("", response_model=list[AdminBookingOut])
def list_tenant_bookings(
    status: StatusFilter = None,
    technician_id: uuid.UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    principal: Principal = Manage,
    db: Session = Depends(get_db),
) -> list[AdminBookingOut]:
    _tenant(principal)
    return service.list_for_tenant(
        db,
        principal,
        status=_status(status),
        technician_id=technician_id,
        limit=limit,
        offset=offset,
    )


@admin_router.get("/{booking_id}", response_model=AdminBookingOut)
def get_tenant_booking(
    booking_id: uuid.UUID, principal: Principal = Manage, db: Session = Depends(get_db)
) -> AdminBookingOut:
    _tenant(principal)
    return service.get_for_tenant(db, principal, booking_id)


@admin_router.post("/{booking_id}/confirm", response_model=AdminBookingOut)
def confirm_booking(
    booking_id: uuid.UUID, principal: Principal = Manage, db: Session = Depends(get_db)
) -> AdminBookingOut:
    _tenant(principal)
    return service.confirm(db, principal, booking_id)


@admin_router.post("/{booking_id}/assign", response_model=AdminBookingOut)
def assign_booking(
    booking_id: uuid.UUID,
    data: AssignTechnician,
    principal: Principal = Manage,
    db: Session = Depends(get_db),
) -> AdminBookingOut:
    _tenant(principal)
    return service.assign(db, principal, booking_id, data.technician_id)


@admin_router.post("/{booking_id}/unassign", response_model=AdminBookingOut)
def unassign_booking(
    booking_id: uuid.UUID, principal: Principal = Manage, db: Session = Depends(get_db)
) -> AdminBookingOut:
    _tenant(principal)
    return service.unassign(db, principal, booking_id)


@admin_router.post("/{booking_id}/cancel", response_model=AdminBookingOut)
def cancel_tenant_booking(
    booking_id: uuid.UUID,
    data: Reason | None = None,
    principal: Principal = Manage,
    db: Session = Depends(get_db),
) -> AdminBookingOut:
    _tenant(principal)
    return service.cancel_for_tenant(db, principal, booking_id, data.reason if data else None)


# ----------------------------------- technician -------------------------------------------------


@technician_router.get("", response_model=list[JobOut])
def list_jobs(
    status: StatusFilter = None,
    limit: Limit = 50,
    offset: Offset = 0,
    principal: Principal = JobsRead,
    db: Session = Depends(get_db),
) -> list[JobOut]:
    _tenant(principal)
    return service.list_jobs(db, principal, status=_status(status), limit=limit, offset=offset)


@technician_router.get("/{booking_id}", response_model=JobOut)
def get_job(
    booking_id: uuid.UUID, principal: Principal = JobsRead, db: Session = Depends(get_db)
) -> JobOut:
    _tenant(principal)
    return service.get_job(db, principal, booking_id)


@technician_router.post("/{booking_id}/accept", response_model=JobOut)
def accept_job(
    booking_id: uuid.UUID, principal: Principal = JobsWrite, db: Session = Depends(get_db)
) -> JobOut:
    _tenant(principal)
    return service.accept(db, principal, booking_id)


@technician_router.post("/{booking_id}/reject", status_code=204)
def reject_job(
    booking_id: uuid.UUID,
    data: Reason | None = None,
    principal: Principal = JobsWrite,
    db: Session = Depends(get_db),
) -> Response:
    _tenant(principal)
    service.reject(db, principal, booking_id, data.reason if data else None)
    return Response(status_code=204)


@technician_router.post("/{booking_id}/start", response_model=JobOut)
def start_job(
    booking_id: uuid.UUID, principal: Principal = JobsWrite, db: Session = Depends(get_db)
) -> JobOut:
    _tenant(principal)
    return service.start(db, principal, booking_id)


@technician_router.post("/{booking_id}/complete", response_model=JobOut)
def complete_job(
    booking_id: uuid.UUID, principal: Principal = JobsWrite, db: Session = Depends(get_db)
) -> JobOut:
    _tenant(principal)
    return service.complete(db, principal, booking_id)
