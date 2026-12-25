"""baseline (no tables yet)

Revision ID: 0001
Revises:
Create Date: 2026-12-02

Establishes the migration history. Tables arrive with their modules
(tenants/users in Phase 3-4, bookings in Phase 5, ...).
"""

from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
