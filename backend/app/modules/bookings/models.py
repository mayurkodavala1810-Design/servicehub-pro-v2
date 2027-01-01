import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

_STATUSES = "('PENDING','CONFIRMED','ASSIGNED','ACCEPTED','IN_PROGRESS','COMPLETED','CANCELLED')"


class Booking(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A customer's request for a service from one company (tenant).

    Price, duration, service name and the address are COPIED onto the booking, so later edits to
    the catalog or the customer's address book never rewrite history.
    """

    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_bookings_tenant_id_id"),
        ForeignKeyConstraint(["tenant_id", "service_id"], ["services.tenant_id", "services.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "technician_id"], ["technicians.tenant_id", "technicians.id"]
        ),
        CheckConstraint(f"status IN {_STATUSES}", name="status_valid"),
        # Someone is on the job whenever the status says so. CONFIRMED may still carry the
        # technician who just handed the job back, until the admin reassigns or un-assigns it.
        CheckConstraint(
            "(status IN ('ASSIGNED','ACCEPTED','IN_PROGRESS','COMPLETED')"
            " AND technician_id IS NOT NULL)"
            " OR status IN ('CONFIRMED','CANCELLED')"
            " OR (status = 'PENDING' AND technician_id IS NULL)",
            name="technician_matches_status",
        ),
        CheckConstraint("price_cents >= 0", name="price_non_negative"),
        Index("ix_bookings_tenant_id_status", "tenant_id", "status"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    service_id: Mapped[uuid.UUID] = mapped_column()
    technician_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    # snapshots
    service_name: Mapped[str] = mapped_column(String(120))
    price_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    duration_minutes: Mapped[int] = mapped_column(Integer)
    address_label: Mapped[str] = mapped_column(String(40))
    address_line1: Mapped[str] = mapped_column(String(200))
    address_line2: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address_city: Mapped[str] = mapped_column(String(100))
    address_state: Mapped[str] = mapped_column(String(100))
    address_postal_code: Mapped[str] = mapped_column(String(20))
    address_country: Mapped[str] = mapped_column(String(2))


class BookingStatusHistory(UUIDPrimaryKeyMixin, Base):
    """Append-only log of every status change (no UPDATE or DELETE is permitted by the database)."""

    __tablename__ = "booking_status_history"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "booking_id"], ["bookings.tenant_id", "bookings.id"]),
        Index("ix_booking_status_history_booking_id", "booking_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    booking_id: Mapped[uuid.UUID] = mapped_column()
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20))
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
