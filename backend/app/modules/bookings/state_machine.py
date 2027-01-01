"""The booking life cycle as data. Pure functions, no database: easy to read and to test.

PENDING -> CONFIRMED -> ASSIGNED -> ACCEPTED -> IN_PROGRESS -> COMPLETED
ASSIGNED -> CONFIRMED                       (technician rejects, or the admin un-assigns)
PENDING | CONFIRMED | ASSIGNED | ACCEPTED -> CANCELLED
"""

from enum import StrEnum

from app.core.errors import AppError


class BookingStatus(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    ASSIGNED = "ASSIGNED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


S = BookingStatus

# Who is acting. "CUSTOMER" and "TECHNICIAN" additionally must be THE customer / THE assigned
# technician of the booking; the service layer checks that, the database policies re-check it.
ACTOR_CUSTOMER = "CUSTOMER"
ACTOR_TECHNICIAN = "TECHNICIAN"
ACTOR_ADMIN = "TENANT_ADMIN"

# (from, to) -> actors allowed to make exactly that move
TRANSITIONS: dict[tuple[S, S], frozenset[str]] = {
    (S.PENDING, S.CONFIRMED): frozenset({ACTOR_ADMIN}),
    (S.CONFIRMED, S.ASSIGNED): frozenset({ACTOR_ADMIN}),
    (S.ASSIGNED, S.ACCEPTED): frozenset({ACTOR_TECHNICIAN}),
    (S.ASSIGNED, S.CONFIRMED): frozenset({ACTOR_TECHNICIAN, ACTOR_ADMIN}),
    (S.ACCEPTED, S.IN_PROGRESS): frozenset({ACTOR_TECHNICIAN}),
    (S.IN_PROGRESS, S.COMPLETED): frozenset({ACTOR_TECHNICIAN}),
    (S.PENDING, S.CANCELLED): frozenset({ACTOR_CUSTOMER, ACTOR_ADMIN}),
    (S.CONFIRMED, S.CANCELLED): frozenset({ACTOR_CUSTOMER, ACTOR_ADMIN}),
    (S.ASSIGNED, S.CANCELLED): frozenset({ACTOR_CUSTOMER, ACTOR_ADMIN}),
    (S.ACCEPTED, S.CANCELLED): frozenset({ACTOR_CUSTOMER, ACTOR_ADMIN}),
}

TERMINAL = frozenset({S.COMPLETED, S.CANCELLED})
STATUSES_WITH_TECHNICIAN = frozenset({S.ASSIGNED, S.ACCEPTED, S.IN_PROGRESS, S.COMPLETED})


def check_transition(current: str, target: BookingStatus, actor: str) -> None:
    """Raise 409 for a move the state machine does not allow, 403 if this actor may not make it."""
    try:
        current_status = BookingStatus(current)
    except ValueError:  # a value the code does not know: refuse rather than guess
        raise AppError(409, "invalid_status", "Booking is in an unknown state") from None
    allowed = TRANSITIONS.get((current_status, target))
    if allowed is None:
        raise AppError(
            409,
            "invalid_transition",
            f"A booking that is {current_status.value} cannot become {target.value}",
        )
    if actor not in allowed:
        raise AppError(403, "transition_not_allowed", "You may not make this change")
