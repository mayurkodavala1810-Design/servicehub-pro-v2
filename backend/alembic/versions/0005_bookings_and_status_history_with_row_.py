"""bookings and status history (with row-level security)

Revision ID: 0005
Revises: 0004
Create Date: 2027-01-01 15:51:37.547752
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bookings",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("technician_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("address_label", sa.String(length=40), nullable=False),
        sa.Column("address_line1", sa.String(length=200), nullable=False),
        sa.Column("address_line2", sa.String(length=200), nullable=True),
        sa.Column("address_city", sa.String(length=100), nullable=False),
        sa.Column("address_state", sa.String(length=100), nullable=False),
        sa.Column("address_postal_code", sa.String(length=20), nullable=False),
        sa.Column("address_country", sa.String(length=2), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status IN ('ASSIGNED','ACCEPTED','IN_PROGRESS','COMPLETED')"
            " AND technician_id IS NOT NULL)"
            " OR status IN ('CONFIRMED','CANCELLED')"
            " OR (status = 'PENDING' AND technician_id IS NULL)",
            name=op.f("ck_bookings_technician_matches_status"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','CONFIRMED','ASSIGNED','ACCEPTED',"
            "'IN_PROGRESS','COMPLETED','CANCELLED')",
            name=op.f("ck_bookings_status_valid"),
        ),
        sa.CheckConstraint("price_cents >= 0", name=op.f("ck_bookings_price_non_negative")),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["users.id"],
            name=op.f("fk_bookings_customer_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "service_id"],
            ["services.tenant_id", "services.id"],
            name=op.f("fk_bookings_tenant_id_services"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "technician_id"],
            ["technicians.tenant_id", "technicians.id"],
            name=op.f("fk_bookings_tenant_id_technicians"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_bookings_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bookings")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_bookings_tenant_id_id"),
    )
    op.create_index(op.f("ix_bookings_customer_id"), "bookings", ["customer_id"], unique=False)
    op.create_index(op.f("ix_bookings_technician_id"), "bookings", ["technician_id"], unique=False)
    op.create_index(op.f("ix_bookings_tenant_id"), "bookings", ["tenant_id"], unique=False)
    op.create_index(
        "ix_bookings_tenant_id_status", "bookings", ["tenant_id", "status"], unique=False
    )
    op.create_table(
        "booking_status_history",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("booking_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_role", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_booking_status_history_actor_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "booking_id"],
            ["bookings.tenant_id", "bookings.id"],
            name=op.f("fk_booking_status_history_tenant_id_bookings"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_booking_status_history_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_status_history")),
    )
    op.create_index(
        "ix_booking_status_history_booking_id",
        "booking_status_history",
        ["booking_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_booking_status_history_tenant_id"),
        "booking_status_history",
        ["tenant_id"],
        unique=False,
    )

    # --- row-level security -------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_role() RETURNS text LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.role', true), '') $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION app_role() TO servicehub_app")
    for table in ("bookings", "booking_status_history"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    own_tech = (
        "technician_id IN (SELECT t.id FROM technicians t"
        " WHERE t.user_id = app_user_id() AND t.tenant_id = app_tenant_id())"
    )
    # Who can SEE a booking: its customer; its company's admins; the technician assigned to it.
    # Platform admins deliberately cannot (customer addresses are personal data).
    op.execute(
        f"""
        CREATE POLICY bookings_select ON bookings FOR SELECT USING (
            (app_role() = 'CUSTOMER' AND customer_id = app_user_id())
            OR (tenant_id = app_tenant_id() AND app_role() = 'TENANT_ADMIN')
            OR (tenant_id = app_tenant_id() AND app_role() = 'TECHNICIAN' AND {own_tech})
        )
        """
    )
    # A customer may create only a PENDING, unassigned booking for themselves, for an ACTIVE
    # service that they can see (the services policy hides inactive ones and suspended companies).
    op.execute(
        """
        CREATE POLICY bookings_insert ON bookings FOR INSERT WITH CHECK (
            app_role() = 'CUSTOMER' AND customer_id = app_user_id()
            AND status = 'PENDING' AND technician_id IS NULL
            AND EXISTS (SELECT 1 FROM services s
                        WHERE s.id = bookings.service_id AND s.tenant_id = bookings.tenant_id
                          AND s.is_active)
        )
        """
    )
    # Customers can only ever move their own booking to CANCELLED.
    op.execute(
        """
        CREATE POLICY bookings_update_customer ON bookings FOR UPDATE
        USING (app_role() = 'CUSTOMER' AND customer_id = app_user_id())
        WITH CHECK (app_role() = 'CUSTOMER' AND customer_id = app_user_id()
                    AND status = 'CANCELLED')
        """
    )
    op.execute(
        """
        CREATE POLICY bookings_update_admin ON bookings FOR UPDATE
        USING (tenant_id = app_tenant_id() AND app_role() = 'TENANT_ADMIN')
        WITH CHECK (tenant_id = app_tenant_id() AND app_role() = 'TENANT_ADMIN')
        """
    )
    # Technicians may act only on a job that is currently theirs to act on (ASSIGNED, ACCEPTED or
    # IN_PROGRESS), and only toward accepted / in progress / completed, or hand it back
    # (CONFIRMED). Handing back keeps technician_id: PostgreSQL requires the updated row to stay
    # visible to the person who updated it. Access ends when the admin reassigns or un-assigns.
    op.execute(
        f"""
        CREATE POLICY bookings_update_technician ON bookings FOR UPDATE
        USING (
            tenant_id = app_tenant_id() AND app_role() = 'TECHNICIAN' AND {own_tech}
            AND status IN ('ASSIGNED','ACCEPTED','IN_PROGRESS')
        )
        WITH CHECK (
            tenant_id = app_tenant_id() AND app_role() = 'TECHNICIAN' AND {own_tech}
            AND status IN ('CONFIRMED','ACCEPTED','IN_PROGRESS','COMPLETED')
        )
        """
    )
    # No DELETE policy: bookings are never deleted.

    # History: readable wherever the booking is readable; append-only (no UPDATE/DELETE policy).
    op.execute(
        """
        CREATE POLICY booking_status_history_select ON booking_status_history FOR SELECT
        USING (EXISTS (SELECT 1 FROM bookings b WHERE b.id = booking_status_history.booking_id))
        """
    )
    op.execute(
        """
        CREATE POLICY booking_status_history_insert ON booking_status_history FOR INSERT
        WITH CHECK (
            actor_user_id = app_user_id() AND actor_role = app_role()
            AND EXISTS (SELECT 1 FROM bookings b WHERE b.id = booking_status_history.booking_id)
        )
        """
    )

    # Integrity that holds even if application code is wrong: what was booked, for whom, at what
    # price and where can never be edited, and a finished or cancelled booking can never change.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION bookings_guard() RETURNS trigger LANGUAGE plpgsql AS
        $$
        BEGIN
            IF OLD.status IN ('COMPLETED', 'CANCELLED') THEN
                RAISE EXCEPTION 'booking is %, it can no longer change', OLD.status
                    USING ERRCODE = '23514';
            END IF;
            IF (NEW.tenant_id, NEW.customer_id, NEW.service_id, NEW.scheduled_at, NEW.notes,
                NEW.service_name, NEW.price_cents, NEW.currency, NEW.duration_minutes,
                NEW.address_label, NEW.address_line1, NEW.address_line2, NEW.address_city,
                NEW.address_state, NEW.address_postal_code, NEW.address_country)
               IS DISTINCT FROM
               (OLD.tenant_id, OLD.customer_id, OLD.service_id, OLD.scheduled_at, OLD.notes,
                OLD.service_name, OLD.price_cents, OLD.currency, OLD.duration_minutes,
                OLD.address_label, OLD.address_line1, OLD.address_line2, OLD.address_city,
                OLD.address_state, OLD.address_postal_code, OLD.address_country) THEN
                RAISE EXCEPTION 'booking details are immutable' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER bookings_guard BEFORE UPDATE ON bookings"
        " FOR EACH ROW EXECUTE FUNCTION bookings_guard()"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_booking_status_history_tenant_id"), table_name="booking_status_history")
    op.drop_index("ix_booking_status_history_booking_id", table_name="booking_status_history")
    op.drop_table("booking_status_history")
    op.drop_index("ix_bookings_tenant_id_status", table_name="bookings")
    op.drop_index(op.f("ix_bookings_tenant_id"), table_name="bookings")
    op.drop_index(op.f("ix_bookings_technician_id"), table_name="bookings")
    op.drop_index(op.f("ix_bookings_customer_id"), table_name="bookings")
    op.drop_table("bookings")
    op.execute("DROP FUNCTION IF EXISTS bookings_guard()")
    op.execute("DROP FUNCTION IF EXISTS app_role()")
