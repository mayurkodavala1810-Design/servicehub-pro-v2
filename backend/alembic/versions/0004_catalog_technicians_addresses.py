"""service catalog, technician profiles, customer addresses (with row-level security)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-26 15:35:25.586464
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

RLS_TABLES = (
    "service_categories",
    "services",
    "technicians",
    "technician_skills",
)

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "addresses",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=40), nullable=False),
        sa.Column("line1", sa.String(length=200), nullable=False),
        sa.Column("line2", sa.String(length=200), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("postal_code", sa.String(length=20), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_addresses_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_addresses")),
    )
    op.create_index(op.f("ix_addresses_user_id"), "addresses", ["user_id"], unique=False)
    op.create_table(
        "service_categories",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_service_categories_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_categories")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_service_categories_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_service_categories_tenant_id_name")),
    )
    op.create_index(
        op.f("ix_service_categories_tenant_id"), "service_categories", ["tenant_id"], unique=False
    )
    op.create_table(
        "technicians",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("bio", sa.String(length=1000), nullable=True),
        sa.Column("is_available", sa.Boolean(), nullable=False),
        sa.Column("verification_status", sa.String(length=20), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_technicians_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_technicians_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technicians")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_technicians_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "user_id", name=op.f("uq_technicians_tenant_id_user_id")),
    )
    op.create_index(op.f("ix_technicians_tenant_id"), "technicians", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_technicians_user_id"), "technicians", ["user_id"], unique=False)
    op.create_table(
        "services",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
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
        sa.CheckConstraint("duration_minutes > 0", name=op.f("ck_services_duration_positive")),
        sa.CheckConstraint("price_cents >= 0", name=op.f("ck_services_price_non_negative")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["service_categories.tenant_id", "service_categories.id"],
            name=op.f("fk_services_tenant_id_service_categories"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_services_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_services")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_services_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_services_tenant_id_name")),
    )
    op.create_index(op.f("ix_services_category_id"), "services", ["category_id"], unique=False)
    op.create_index(op.f("ix_services_tenant_id"), "services", ["tenant_id"], unique=False)
    op.create_table(
        "technician_skills",
        sa.Column("technician_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["service_categories.tenant_id", "service_categories.id"],
            name=op.f("fk_technician_skills_tenant_id_service_categories"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "technician_id"],
            ["technicians.tenant_id", "technicians.id"],
            name=op.f("fk_technician_skills_tenant_id_technicians"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_technician_skills_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("technician_id", "category_id", name=op.f("pk_technician_skills")),
    )
    op.create_index(
        op.f("ix_technician_skills_tenant_id"), "technician_skills", ["tenant_id"], unique=False
    )

    # --- row-level security -------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_public_read() RETURNS boolean LANGUAGE sql STABLE AS
        $$ SELECT coalesce(current_setting('app.public_read', true), 'false') = 'true' $$
        """
    )

    # Existing technician memberships get a (pending) profile. Done before RLS is switched on.
    op.execute(
        """
        INSERT INTO technicians (id, tenant_id, user_id, is_available, verification_status)
        SELECT gen_random_uuid(), tenant_id, user_id, true, 'pending'
        FROM tenant_memberships WHERE role = 'TECHNICIAN'
        ON CONFLICT DO NOTHING
        """
    )

    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        # Writes: only inside the caller's own tenant. Even platform admins cannot edit a
        # company's catalog or staff profiles.
        op.execute(
            f"""
            CREATE POLICY {table}_write ON {table} FOR ALL
            USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())
            """
        )

    # Technician data: own tenant, or platform admin (read only).
    for table in ("technicians", "technician_skills"):
        op.execute(
            f"""
            CREATE POLICY {table}_read ON {table} FOR SELECT
            USING (tenant_id = app_tenant_id() OR app_is_platform_admin())
            """
        )

    # Marketplace: any signed-in user (or the public catalog endpoint) may read ACTIVE listings
    # of ACTIVE companies. Inactive listings stay visible to their own tenant only.
    op.execute(
        """
        CREATE POLICY service_categories_read ON service_categories FOR SELECT
        USING (
            tenant_id = app_tenant_id() OR app_is_platform_admin()
            OR (
                is_active
                AND (app_user_id() IS NOT NULL OR app_public_read())
                AND EXISTS (SELECT 1 FROM tenants t
                            WHERE t.id = service_categories.tenant_id AND t.status = 'active')
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY services_read ON services FOR SELECT
        USING (
            tenant_id = app_tenant_id() OR app_is_platform_admin()
            OR (
                is_active
                AND (app_user_id() IS NOT NULL OR app_public_read())
                AND EXISTS (SELECT 1 FROM tenants t
                            WHERE t.id = services.tenant_id AND t.status = 'active')
                AND EXISTS (SELECT 1 FROM service_categories c
                            WHERE c.id = services.category_id AND c.is_active)
            )
        )
        """
    )

    # Addresses belong to one user and are visible to nobody else (not even platform admins).
    op.execute("ALTER TABLE addresses ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE addresses FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY addresses_owner ON addresses FOR ALL
        USING (user_id = app_user_id()) WITH CHECK (user_id = app_user_id())
        """
    )

    # The marketplace needs to show which company offers a service: active companies are public
    # information for signed-in users and for the public catalog.
    op.execute("DROP POLICY tenants_read ON tenants")
    op.execute(
        """
        CREATE POLICY tenants_read ON tenants FOR SELECT
        USING (
            id = app_tenant_id()
            OR app_is_platform_admin()
            OR EXISTS (
                SELECT 1 FROM tenant_memberships m
                WHERE m.tenant_id = tenants.id AND m.user_id = app_user_id()
            )
            OR (status = 'active' AND (app_user_id() IS NOT NULL OR app_public_read()))
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_read ON tenants")
    op.execute(
        """
        CREATE POLICY tenants_read ON tenants FOR SELECT
        USING (
            id = app_tenant_id()
            OR app_is_platform_admin()
            OR EXISTS (
                SELECT 1 FROM tenant_memberships m
                WHERE m.tenant_id = tenants.id AND m.user_id = app_user_id()
            )
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS addresses_owner ON addresses")
    for table in RLS_TABLES:
        for suffix in ("write", "read"):
            op.execute(f"DROP POLICY IF EXISTS {table}_{suffix} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS app_public_read()")
    op.drop_index(op.f("ix_technician_skills_tenant_id"), table_name="technician_skills")
    op.drop_table("technician_skills")
    op.drop_index(op.f("ix_services_tenant_id"), table_name="services")
    op.drop_index(op.f("ix_services_category_id"), table_name="services")
    op.drop_table("services")
    op.drop_index(op.f("ix_technicians_user_id"), table_name="technicians")
    op.drop_index(op.f("ix_technicians_tenant_id"), table_name="technicians")
    op.drop_table("technicians")
    op.drop_index(op.f("ix_service_categories_tenant_id"), table_name="service_categories")
    op.drop_table("service_categories")
    op.drop_index(op.f("ix_addresses_user_id"), table_name="addresses")
    op.drop_table("addresses")
