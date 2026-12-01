from fastapi.testclient import TestClient
from pydantic import BaseModel


def test_404_uses_standard_error_shape(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "http_404"
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_validation_error_does_not_echo_submitted_input(app):
    class Login(BaseModel):
        email: str
        password: str

    @app.post("/_test/login")
    def login(body: Login):
        return {}

    response = TestClient(app).post(
        "/_test/login", json={"email": 123, "password": "hunter2-secret"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert "hunter2-secret" not in response.text


def test_unhandled_exception_returns_generic_500(app):
    @app.get("/_test/boom")
    def boom():
        raise RuntimeError("internal detail that must not leak")

    response = TestClient(app, raise_server_exceptions=False).get("/_test/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "internal detail" not in response.text
    assert response.headers["X-Request-ID"]
