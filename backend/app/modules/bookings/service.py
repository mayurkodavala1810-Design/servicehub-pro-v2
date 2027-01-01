"""Booking rules. Every read/write filters by the caller's identity in code (customer, tenant or
assigned technician) AND is confined by row-level security. Moves between statuses go through
the state machine and are recorded in the append-only history."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.core.errors import AppError
from app.modules.addresses.models import Address
from app.modules.auth.dependencies import Principal
from app.modules.bookings.models import Booking, BookingStatusHistory
from app.modules.bookings.schemas import (
    AddressSnapshot,
    AdminBookingOut,
    BookingCreate,
    BookingOut,
    HistoryEntry,
    JobOut,
    utc,
)
from app.modules.bookings.state_machine import (
    ACTOR_ADMIN,
    ACTOR_CUSTOMER,
    ACTOR_TECHNICIAN,
    STATUSES_WITH_TECHNICIAN,
    BookingStatus,
    check_transition,
)
from app.modules.catalog.models import Service, ServiceCategory
from app.modules.technicians.models import (
    VERIFICATION_VERIFIED,
    Technician,
    TechnicianSkill,
)
from app.modules.tenants.models import TENANT_STATUS_ACTIVE, Tenant
from app.modules.users.models import User

S = BookingStatus
_WITH_TECH = {s.value for s in STATUSES_WITH_TECHNICIAN}
_JOB_VISIBLE = _WITH_TECH | {S.CANCELLED.value}


# ----------------------------------- presentation -----------------------------------------------


def _address(b: Booking) -> AddressSnapshot:
    return AddressSnapshot(
        label=b.address_label,
        line1=b.address_line1,
        line2=b.address_line2,
        city=b.address_city,
        state=b.address_state,
        postal_code=b.address_postal_code,
        country=b.address_country,
    )


def _history(db: Session, booking_id: uuid.UUID) -> list[HistoryEntry]:
    rows = db.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == booking_id)
        .order_by(BookingStatusHistory.created_at, BookingStatusHistory.id)
    ).scalars()
    return [
        HistoryEntry(
            from_status=h.from_status,
            to_status=h.to_status,
            actor_role=h.actor_role,
            note=h.note,
            created_at=utc(h.created_at),
        )
        for h in rows
    ]


def _customer_out(db: Session, b: Booking, *, with_history: bool = False) -> BookingOut:
    return BookingOut(
        id=b.id,
        tenant_id=b.tenant_id,
        status=b.status,
        service_id=b.service_id,
        service_name=b.service_name,
        price_cents=b.price_cents,
        currency=b.currency,
        duration_minutes=b.duration_minutes,
        scheduled_at=utc(b.scheduled_at),
        notes=b.notes,
        address=_address(b),
        technician_assigned=b.status in _WITH_TECH,
        created_at=utc(b.created_at),
        history=_history(db, b.id) if with_history else None,
    )


def _admin_out(
    db: Session, b: Booking, customer: User, tech_user: User | None, *, with_history: bool = False
) -> AdminBookingOut:
    base = _customer_out(db, b, with_history=with_history)
    return AdminBookingOut(
        **base.model_dump(),
        customer_name=customer.full_name,
        customer_email=customer.email,
        technician_id=b.technician_id if b.status in _WITH_TECH else None,
        technician_name=tech_user.full_name if tech_user and b.status in _WITH_TECH else None,
    )


def _job_out(db: Session, b: Booking, customer: User, *, with_history: bool = False) -> JobOut:
    return JobOut(
        id=b.id,
        status=b.status,
        service_name=b.service_name,
        duration_minutes=b.duration_minutes,
        scheduled_at=utc(b.scheduled_at),
        notes=b.notes,
        address=_address(b),
        customer_name=customer.full_name,
        history=_history(db, b.id) if with_history else None,
    )


# ----------------------------------- internals --------------------------------------------------


def _record(
    db: Session,
    booking: Booking,
    from_status: str | None,
    to_status: str,
    principal: Principal,
    note: str | None,
) -> None:
    db.add(
        BookingStatusHistory(
            tenant_id=booking.tenant_id,
            booking_id=booking.id,
            from_status=from_status,
            to_status=to_status,
            actor_user_id=principal.user_id,
            actor_role=principal.role.value,
            note=note,
            created_at=datetime.now(UTC),  # microsecond resolution keeps the order exact
        )
    )


def _lock(stmt):
    """Row lock so two simultaneous moves on one booking cannot both pass the state check."""
    return stmt.with_for_update()


def _not_found() -> AppError:
    # Missing, someone else's, or another tenant's: indistinguishable, so nothing leaks.
    return AppError(404, "booking_not_found", "Booking not found")


def _own_technician(db: Session, principal: Principal) -> Technician:
    tech = db.execute(
        select(Technician).where(
            Technician.tenant_id == principal.tenant_id, Technician.user_id == principal.user_id
        )
    ).scalar_one_or_none()
    if tech is None:
        raise AppError(404, "technician_not_found", "Technician profile not found")
    return tech


def _move(
    db: Session,
    booking: Booking,
    target: BookingStatus,
    actor: str,
    principal: Principal,
    note: str | None = None,
    *,
    technician_id: uuid.UUID | None = None,
    clear_technician: bool = False,
) -> None:
    check_transition(booking.status, target, actor)
    previous = booking.status
    # History first: its policy requires the booking to be visible to the actor, and after some
    # moves (a technician rejecting a job) it no longer is.
    _record(db, booking, previous, target.value, principal, note)
    db.flush()
    booking.status = target.value
    if technician_id is not None:
        booking.technician_id = technician_id
    if clear_technician or (target is S.CANCELLED and previous == S.CONFIRMED.value):
        # (a CONFIRMED booking can carry a technician who handed it back: drop that link)
        booking.technician_id = None
    db.commit()


# ----------------------------------- customer ---------------------------------------------------


def create_booking(db: Session, principal: Principal, data: BookingCreate) -> BookingOut:
    found = db.execute(
        select(Service, Tenant)
        .join(Tenant, Tenant.id == Service.tenant_id)
        .join(
            ServiceCategory,
            (ServiceCategory.id == Service.category_id)
            & (ServiceCategory.tenant_id == Service.tenant_id),
        )
        .where(
            Service.id == data.service_id,
            Service.is_active.is_(True),
            ServiceCategory.is_active.is_(True),
            Tenant.status == TENANT_STATUS_ACTIVE,
        )
    ).first()
    if found is None:
        raise AppError(404, "service_not_found", "Service not found")
    service, _tenant = found

    address = db.execute(
        select(Address).where(Address.id == data.address_id, Address.user_id == principal.user_id)
    ).scalar_one_or_none()
    if address is None:
        raise AppError(404, "address_not_found", "Address not found")

    booking = Booking(
        tenant_id=service.tenant_id,  # from the service, never from the client
        customer_id=principal.user_id,
        service_id=service.id,
        status=S.PENDING.value,
        scheduled_at=data.scheduled_at,
        notes=data.notes,
        service_name=service.name,
        price_cents=service.price_cents,
        currency=service.currency,
        duration_minutes=service.duration_minutes,
        address_label=address.label,
        address_line1=address.line1,
        address_line2=address.line2,
        address_city=address.city,
        address_state=address.state,
        address_postal_code=address.postal_code,
        address_country=address.country,
    )
    db.add(booking)
    db.flush()
    _record(db, booking, None, S.PENDING.value, principal, None)
    db.commit()
    return _customer_out(db, booking, with_history=True)


def list_own(
    db: Session, principal: Principal, *, status: str | None, limit: int, offset: int
) -> list[BookingOut]:
    stmt = select(Booking).where(Booking.customer_id == principal.user_id)
    if status:
        stmt = stmt.where(Booking.status == status)
    rows = db.execute(
        stmt.order_by(Booking.created_at.desc(), Booking.id).limit(limit).offset(offset)
    ).scalars()
    return [_customer_out(db, b) for b in rows]


def _own_booking(db: Session, principal: Principal, booking_id: uuid.UUID, *, lock=False):
    stmt = select(Booking).where(Booking.id == booking_id, Booking.customer_id == principal.user_id)
    booking = db.execute(_lock(stmt) if lock else stmt).scalar_one_or_none()
    if booking is None:
        raise _not_found()
    return booking


def get_own(db: Session, principal: Principal, booking_id: uuid.UUID) -> BookingOut:
    return _customer_out(db, _own_booking(db, principal, booking_id), with_history=True)


def cancel_own(
    db: Session, principal: Principal, booking_id: uuid.UUID, reason: str | None
) -> BookingOut:
    booking = _own_booking(db, principal, booking_id, lock=True)
    _move(db, booking, S.CANCELLED, ACTOR_CUSTOMER, principal, reason)
    return _customer_out(db, booking, with_history=True)


# ----------------------------------- tenant admin -----------------------------------------------


def _admin_query(principal: Principal):
    tech_user = aliased(User)
    customer = aliased(User)
    stmt = (
        select(Booking, customer, tech_user)
        .join(customer, customer.id == Booking.customer_id)
        .outerjoin(Technician, Technician.id == Booking.technician_id)
        .outerjoin(tech_user, tech_user.id == Technician.user_id)
        .where(Booking.tenant_id == principal.tenant_id)
    )
    return stmt


def list_for_tenant(
    db: Session,
    principal: Principal,
    *,
    status: str | None,
    technician_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> list[AdminBookingOut]:
    stmt = _admin_query(principal)
    if status:
        stmt = stmt.where(Booking.status == status)
    if technician_id:
        stmt = stmt.where(Booking.technician_id == technician_id)
    rows = db.execute(
        stmt.order_by(Booking.scheduled_at, Booking.id).limit(limit).offset(offset)
    ).all()
    return [_admin_out(db, b, c, t) for b, c, t in rows]


def _tenant_booking(db: Session, principal: Principal, booking_id: uuid.UUID, *, lock=False):
    booking = db.execute(
        _lock(
            select(Booking).where(
                Booking.id == booking_id, Booking.tenant_id == principal.tenant_id
            )
        )
        if lock
        else select(Booking).where(
            Booking.id == booking_id, Booking.tenant_id == principal.tenant_id
        )
    ).scalar_one_or_none()
    if booking is None:
        raise _not_found()
    return booking


def _admin_view(db: Session, principal: Principal, booking_id: uuid.UUID) -> AdminBookingOut:
    row = db.execute(_admin_query(principal).where(Booking.id == booking_id)).first()
    if row is None:
        raise _not_found()
    b, c, t = row
    return _admin_out(db, b, c, t, with_history=True)


def get_for_tenant(db: Session, principal: Principal, booking_id: uuid.UUID) -> AdminBookingOut:
    return _admin_view(db, principal, booking_id)


def confirm(db: Session, principal: Principal, booking_id: uuid.UUID) -> AdminBookingOut:
    booking = _tenant_booking(db, principal, booking_id, lock=True)
    _move(db, booking, S.CONFIRMED, ACTOR_ADMIN, principal)
    return _admin_view(db, principal, booking_id)


def assign(
    db: Session, principal: Principal, booking_id: uuid.UUID, technician_id: uuid.UUID
) -> AdminBookingOut:
    booking = _tenant_booking(db, principal, booking_id, lock=True)
    tech = db.execute(
        select(Technician).where(
            Technician.id == technician_id, Technician.tenant_id == principal.tenant_id
        )
    ).scalar_one_or_none()
    if tech is None:
        raise AppError(404, "technician_not_found", "Technician not found")
    check_transition(booking.status, S.ASSIGNED, ACTOR_ADMIN)  # state first, then eligibility
    category_id = db.execute(
        select(Service.category_id).where(
            Service.id == booking.service_id, Service.tenant_id == principal.tenant_id
        )
    ).scalar_one()
    has_skill = db.execute(
        select(TechnicianSkill.category_id).where(
            TechnicianSkill.technician_id == tech.id,
            TechnicianSkill.category_id == category_id,
            TechnicianSkill.tenant_id == principal.tenant_id,
        )
    ).first()
    if tech.verification_status != VERIFICATION_VERIFIED or not tech.is_available or not has_skill:
        raise AppError(
            409,
            "technician_not_eligible",
            "Technician must be verified, available and skilled in this service's category",
        )
    _move(db, booking, S.ASSIGNED, ACTOR_ADMIN, principal, technician_id=tech.id)
    return _admin_view(db, principal, booking_id)


def unassign(db: Session, principal: Principal, booking_id: uuid.UUID) -> AdminBookingOut:
    booking = _tenant_booking(db, principal, booking_id, lock=True)
    if booking.status != S.ASSIGNED.value:
        # CONFIRMED is also the target of PENDING -> CONFIRMED, which is not an "unassign".
        raise AppError(409, "invalid_transition", "Only an ASSIGNED booking can be un-assigned")
    _move(db, booking, S.CONFIRMED, ACTOR_ADMIN, principal, "unassigned", clear_technician=True)
    return _admin_view(db, principal, booking_id)


def cancel_for_tenant(
    db: Session, principal: Principal, booking_id: uuid.UUID, reason: str | None
) -> AdminBookingOut:
    booking = _tenant_booking(db, principal, booking_id, lock=True)
    _move(db, booking, S.CANCELLED, ACTOR_ADMIN, principal, reason)
    return _admin_view(db, principal, booking_id)


# ----------------------------------- technician -------------------------------------------------


def _job_query(tech: Technician):
    customer = aliased(User)
    return (
        select(Booking, customer)
        .join(customer, customer.id == Booking.customer_id)
        .where(
            Booking.tenant_id == tech.tenant_id,
            Booking.technician_id == tech.id,
            Booking.status.in_(_JOB_VISIBLE),  # a job handed back is no longer theirs
        )
    )


def list_jobs(
    db: Session, principal: Principal, *, status: str | None, limit: int, offset: int
) -> list[JobOut]:
    tech = _own_technician(db, principal)
    stmt = _job_query(tech)
    if status:
        stmt = stmt.where(Booking.status == status)
    rows = db.execute(
        stmt.order_by(Booking.scheduled_at, Booking.id).limit(limit).offset(offset)
    ).all()
    return [_job_out(db, b, c) for b, c in rows]


def get_job(db: Session, principal: Principal, booking_id: uuid.UUID) -> JobOut:
    tech = _own_technician(db, principal)
    row = db.execute(_job_query(tech).where(Booking.id == booking_id)).first()
    if row is None:
        raise _not_found()
    return _job_out(db, row[0], row[1], with_history=True)


def _job_move(
    db: Session,
    principal: Principal,
    booking_id: uuid.UUID,
    target: BookingStatus,
    note: str | None = None,
    **kw,
) -> JobOut:
    tech = _own_technician(db, principal)
    booking = db.execute(
        _lock(
            select(Booking).where(
                Booking.id == booking_id,
                Booking.tenant_id == tech.tenant_id,
                Booking.technician_id == tech.id,  # only MY jobs; others look non-existent
                Booking.status.in_(_JOB_VISIBLE),
            )
        )
    ).scalar_one_or_none()
    if booking is None:
        raise _not_found()
    _move(db, booking, target, ACTOR_TECHNICIAN, principal, note, **kw)
    return get_job_after(db, principal, booking_id, tech)


def get_job_after(db: Session, principal: Principal, booking_id: uuid.UUID, tech: Technician):
    # After a reject the job is no longer the technician's, so it can no longer be read.
    row = db.execute(_job_query(tech).where(Booking.id == booking_id)).first()
    if row is None:
        return None
    return _job_out(db, row[0], row[1], with_history=True)


def accept(db: Session, principal: Principal, booking_id: uuid.UUID) -> JobOut:
    return _job_move(db, principal, booking_id, S.ACCEPTED)


def reject(db: Session, principal: Principal, booking_id: uuid.UUID, reason: str | None):
    _job_move(db, principal, booking_id, S.CONFIRMED, reason or "rejected")


def start(db: Session, principal: Principal, booking_id: uuid.UUID) -> JobOut:
    return _job_move(db, principal, booking_id, S.IN_PROGRESS)


def complete(db: Session, principal: Principal, booking_id: uuid.UUID) -> JobOut:
    return _job_move(db, principal, booking_id, S.COMPLETED)
