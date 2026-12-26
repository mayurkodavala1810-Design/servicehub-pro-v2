"""row-level security, restricted app role

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-25

Creates the non-owner role the API connects as, the helper functions that read the per-transaction
tenant context, and the policies on tenant-scoped tables.

Run as the database owner (DATABASE_URL). Creating a role needs CREATEROLE or superuser; on a
managed database, create the role once by hand and this step will just reuse it (its password
is never changed by a migration).
"""

import re
from collections.abc import Sequence

from alembic import op

from app.core.config import get_settings

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "servicehub_app"
RLS_TABLES = ("tenants", "tenant_memberships")


def _password_literal() -> str:
    password = get_settings().app_db_password
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{8,128}", password):
        raise RuntimeError("APP_DB_PASSWORD must be 8-128 characters of letters, digits, _ . -")
    return "'" + password + "'"  # safe: validated above, contains no quote characters


def upgrade() -> None:
    # --- restricted role: not superuser, cannot bypass RLS, owns nothing -------------------------
    # The password is set ONLY when the role is first created. A role is shared by every database
    # on the server, so overwriting an existing role's password here (for example while a test
    # creates a throwaway database) would lock the real application out. To rotate it later, run
    # ALTER ROLE servicehub_app PASSWORD '...' and update APP_DB_PASSWORD / APP_DATABASE_URL.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS
                    PASSWORD {_password_literal()};
            END IF;
        END
        $$;
        """
    )
    # Always enforce the safety attributes, even on a pre-existing role (password untouched).
    op.execute(f"ALTER ROLE {APP_ROLE} WITH LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE ALL ON alembic_version FROM {APP_ROLE}")
    # Tables created by later migrations get the same grants automatically.
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )

    # --- tenant context readers (missing/empty setting => NULL/false => no access) ---------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_tenant_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_is_platform_admin() RETURNS boolean LANGUAGE sql STABLE AS
        $$ SELECT coalesce(current_setting('app.is_platform_admin', true), 'false') = 'true' $$
        """
    )

    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    # --- tenant_memberships ----------------------------------------------------------------------
    # Read: my tenant's rows, my own rows (login needs them before a tenant is chosen), or platform.
    op.execute(
        """
        CREATE POLICY memberships_read ON tenant_memberships FOR SELECT
        USING (tenant_id = app_tenant_id() OR user_id = app_user_id() OR app_is_platform_admin())
        """
    )
    # Write: only inside my own tenant (or as platform admin).
    op.execute(
        """
        CREATE POLICY memberships_write ON tenant_memberships FOR ALL
        USING (tenant_id = app_tenant_id() OR app_is_platform_admin())
        WITH CHECK (tenant_id = app_tenant_id() OR app_is_platform_admin())
        """
    )

    # --- tenants ---------------------------------------------------------------------------------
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
    op.execute(
        """
        CREATE POLICY tenants_write ON tenants FOR ALL
        USING (app_is_platform_admin()) WITH CHECK (app_is_platform_admin())
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_write ON tenants")
    op.execute("DROP POLICY IF EXISTS tenants_read ON tenants")
    op.execute("DROP POLICY IF EXISTS memberships_write ON tenant_memberships")
    op.execute("DROP POLICY IF EXISTS memberships_read ON tenant_memberships")
    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_is_platform_admin()")
    op.execute("DROP FUNCTION IF EXISTS app_tenant_id()")
    op.execute("DROP FUNCTION IF EXISTS app_user_id()")
    # The role is cluster-wide and may serve other databases, so it is intentionally kept.
