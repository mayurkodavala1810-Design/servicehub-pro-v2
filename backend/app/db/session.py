"""Database engine and per-request session dependency.

The runtime engine uses APP_DATABASE_URL: a restricted role that PostgreSQL row-level security
applies to. Migrations use DATABASE_URL (the owner) via alembic/env.py.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db import rls as _rls  # noqa: F401  (registers the per-transaction tenant-context hook)


@lru_cache
def get_engine() -> Engine:
    # pool_pre_ping drops dead connections instead of failing a request on them.
    return create_engine(
        get_settings().app_database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
