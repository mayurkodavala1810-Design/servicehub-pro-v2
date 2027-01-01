"""Tenant context for PostgreSQL row-level security.

The policies read transaction-local settings: app.user_id, app.tenant_id,
app.is_platform_admin, app.public_read and app.role. They are set with
set_config(..., is_local=true), so PostgreSQL clears them
when the transaction ends and they cannot leak to the next user of a pooled connection. Because a
service may commit mid-request, a session event re-applies them at the start of every transaction.
"""

import uuid

from sqlalchemy import Connection, event, text
from sqlalchemy.orm import Session, SessionTransaction

_SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :user_id, true),"
    " set_config('app.tenant_id', :tenant_id, true),"
    " set_config('app.is_platform_admin', :platform, true),"
    " set_config('app.public_read', :public_read, true),"
    " set_config('app.role', :role, true)"
)


def _apply(connection: Connection, context: dict[str, str]) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(_SET_CONTEXT, context)


def set_rls_context(
    db: Session,
    *,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    platform: bool = False,
    public_read: bool = False,
    role: str | None = None,
) -> None:
    """Set who is acting. Call only with values taken from verified credentials."""
    context = {
        "user_id": str(user_id) if user_id else "",
        "tenant_id": str(tenant_id) if tenant_id else "",
        "platform": "true" if platform else "false",
        # Lets the unauthenticated public catalog read active listings (and nothing else).
        "public_read": "true" if public_read else "false",
        # The caller's VERIFIED role. Lets policies tell a technician from a tenant admin.
        "role": role or "",
    }
    db.info["rls"] = context
    if db.in_transaction():
        _apply(db.connection(), context)


@event.listens_for(Session, "after_begin")
def _reapply_context(session: Session, _txn: SessionTransaction, connection: Connection) -> None:
    context = session.info.get("rls")
    if context:
        _apply(connection, context)
