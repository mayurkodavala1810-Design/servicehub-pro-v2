import uuid

from sqlalchemy import Boolean, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

VERIFICATION_PENDING = "pending"
VERIFICATION_VERIFIED = "verified"
VERIFICATION_REJECTED = "rejected"


class Technician(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The working profile of a user who holds a TECHNICIAN membership in a tenant."""

    __tablename__ = "technicians"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_technicians_tenant_id_user_id"),
        UniqueConstraint("tenant_id", "id", name="uq_technicians_tenant_id_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bio: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    verification_status: Mapped[str] = mapped_column(String(20), default=VERIFICATION_PENDING)


class TechnicianSkill(Base):
    """A technician can work in a service category. Both sides must belong to the same tenant."""

    __tablename__ = "technician_skills"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "technician_id"], ["technicians.tenant_id", "technicians.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["service_categories.tenant_id", "service_categories.id"],
        ),
    )

    technician_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    category_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
