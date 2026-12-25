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
