import os

# Must be set before the app (and its cached settings) is imported.
os.environ["ENVIRONMENT"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.auth import models as _auth_models  # noqa: E402, F401
from app.modules.tenants import models as _tenant_models  # noqa: E402, F401
from app.modules.users import models as _user_models  # noqa: E402, F401


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def sqlite_session_factory():
    """In-memory SQLite for tests that need a working session but no Postgres features."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def client(app, sqlite_session_factory):
    def _override():
        session = sqlite_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------------------------
# Real-PostgreSQL fixtures (row-level security can only be tested on PostgreSQL).
# They create a throwaway database, run the real Alembic migrations, and connect as the
# restricted application role. Skipped automatically when no PostgreSQL server is reachable.
# ---------------------------------------------------------------------------------------------
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

RLS_TEST_DB = "servicehub_rls_test"
RLS_TEST_APP_PASSWORD = "rls-test-app-password"  # noqa: S105
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _owner_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://servicehub:servicehub@127.0.0.1:5432/servicehub"
    )


@pytest.fixture(scope="session")
def pg_urls():
    owner = make_url(_owner_url())
    admin_engine = create_engine(owner, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {RLS_TEST_DB} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {RLS_TEST_DB}"))
    except Exception as exc:
        admin_engine.dispose()
        pytest.skip(f"PostgreSQL not available for RLS tests: {exc.__class__.__name__}")

    owner_test = owner.set(database=RLS_TEST_DB)
    env = {
        **os.environ,
        "ENVIRONMENT": "test",
        "DATABASE_URL": owner_test.render_as_string(hide_password=False),
        "APP_DB_PASSWORD": RLS_TEST_APP_PASSWORD,
    }
    result = subprocess.run(  # noqa: S603 - fixed arguments, test-only
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade failed:\n{result.stderr[-2000:]}")

    app_test = owner_test.set(username="servicehub_app", password=RLS_TEST_APP_PASSWORD)
    yield {"owner": owner_test, "app": app_test}

    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {RLS_TEST_DB} WITH (FORCE)"))
    admin_engine.dispose()


@pytest.fixture
def pg_engines(pg_urls):
    """(owner_engine, app_engine) on a clean database. Owner is a superuser: it bypasses RLS."""
    owner = create_engine(pg_urls["owner"])
    app_engine = create_engine(
        pg_urls["app"], pool_size=1, max_overflow=0
    )  # 1 conn: reuse is certain
    with owner.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE refresh_tokens, tenant_memberships, tenants, users "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield owner, app_engine
    app_engine.dispose()
    owner.dispose()
