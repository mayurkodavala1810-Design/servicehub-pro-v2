import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import get_db, get_engine


def test_live_returns_ok_and_request_id(client):
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]


def test_valid_incoming_request_id_is_echoed(client):
    response = client.get("/health/live", headers={"X-Request-ID": "abc12345-test"})
    assert response.headers["X-Request-ID"] == "abc12345-test"


def test_unsafe_incoming_request_id_is_replaced(client):
    response = client.get("/health/live", headers={"X-Request-ID": "bad id\twith spaces"})
    assert response.headers["X-Request-ID"] != "bad id\twith spaces"
    assert len(response.headers["X-Request-ID"]) == 36  # generated UUID


def test_ready_ok_when_database_answers(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "up"}}


def test_ready_503_without_leaking_details(app):
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("password=supersecret host=10.0.0.5")

        def close(self):
            pass

    app.dependency_overrides[get_db] = lambda: iter([BrokenSession()])
    response = TestClient(app, raise_server_exceptions=False).get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"database": "down"}}
    assert "supersecret" not in response.text


def _postgres_available() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _postgres_available(), reason="PostgreSQL not reachable at DATABASE_URL")
def test_ready_against_real_postgres(app):
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "up"
