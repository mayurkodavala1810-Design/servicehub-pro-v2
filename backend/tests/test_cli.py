from sqlalchemy import select

from app.modules.users.models import User
from tests.helpers import PASSWORD, login


def test_create_platform_admin_command_creates_a_working_admin(
    client, sqlite_session_factory, monkeypatch
):
    import app.cli as cli

    monkeypatch.setattr(cli, "get_session_factory", lambda: sqlite_session_factory)
    cli.create_platform_admin("root@example.com", "Root", PASSWORD)
    with sqlite_session_factory() as db:
        assert db.execute(select(User)).scalar_one().is_platform_admin is True
    tokens = login(client, "root@example.com").json()
    me = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.json()["role"] == "PLATFORM_ADMIN"
