import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BookingCreate(BaseModel):
    """What a customer sends. Tenant, price and status are never accepted from the client."""

    model_config = ConfigDict(extra="forbid")

    service_id: uuid.UUID
    address_id: uuid.UUID
    scheduled_at: datetime
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("scheduled_at")
    @classmethod
    def _future_and_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone, e.g. 2027-01-05T10:00:00+05:30")
        if value <= datetime.now(UTC):
            raise ValueError("scheduled_at must be in the future")
        return value


class Reason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class AssignTechnician(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technician_id: uuid.UUID


class AddressSnapshot(BaseModel):
    label: str
    line1: str
    line2: str | None
    city: str
    state: str
    postal_code: str
    country: str


class HistoryEntry(BaseModel):
    from_status: str | None
    to_status: str
    actor_role: str
    note: str | None
    created_at: datetime


class BookingOut(BaseModel):
    """The customer's view of their own booking."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    status: str
    service_id: uuid.UUID
    service_name: str
    price_cents: int
    currency: str
    duration_minutes: int
    scheduled_at: datetime
    notes: str | None
    address: AddressSnapshot
    technician_assigned: bool
    created_at: datetime
    history: list[HistoryEntry] | None = None


class AdminBookingOut(BookingOut):
    customer_name: str
    customer_email: str
    technician_id: uuid.UUID | None
    technician_name: str | None


class JobOut(BaseModel):
    """A technician's view of a job assigned to them: the customer's name, never their email."""

    id: uuid.UUID
    status: str
    service_name: str
    duration_minutes: int
    scheduled_at: datetime
    notes: str | None
    address: AddressSnapshot
    customer_name: str
    history: list[HistoryEntry] | None = None


def utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)
