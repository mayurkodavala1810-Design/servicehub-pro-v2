"""Row-level security tests. They run on REAL PostgreSQL as the restricted application role.

Setup data is written through the owner connection (a superuser, which bypasses RLS); every
assertion about isolation is made through the application role.
"""

import uuid

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.rls import set_rls_context
from app.db.session import get_db
from app.main import create_app
from app.modules.auth.dependencies import Principal, get_principal
from app.modules.tenants.models import Tenant, TenantMembership
from tests.helpers import PASSWORD, auth_header, login


@pytest.fixture
def world(pg_engines):
    """Two active tenants + one suspended; an admin in each active one; one user working for
    both; one customer."""
    owner, app_engine = pg_engines
    ids = {name: uuid.uuid4() for name in ("ta", "tb", "tc", "ua", "ub", "uboth", "ucust")}
    pw = hash_password(PASSWORD)
    with owner.begin() as conn:
        for key, slug in (("ta", "tenant-a"), ("tb", "tenant-b")):
            conn.execute(
                text("INSERT INTO tenants (id, name, slug, status) VALUES (:i, :n, :s, 'active')"),
                {"i": ids[key], "n": slug, "s": slug},
            )
        conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug, status)"
                " VALUES (:i, 'c', 'tenant-c', 'suspended')"
            ),
            {"i": ids["tc"]},
        )
        for key, email in (
            ("ua", "admin-a@example.com"),
            ("ub", "admin-b@example.com"),
            ("uboth", "both@example.com"),
            ("ucust", "cust@example.com"),
        ):
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, is_active,"
                    " is_platform_admin) VALUES (:i, :e, :p, 'X', true, false)"
                ),
                {"i": ids[key], "e": email, "p": pw},
            )
        memberships = (
            ("ua", "ta", "TENANT_ADMIN"),
            ("ub", "tb", "TENANT_ADMIN"),
            ("uboth", "ta", "TECHNICIAN"),
            ("uboth", "tb", "TECHNICIAN"),
        )
        for user, tenant, role in memberships:
            conn.execute(
                text(
                    "INSERT INTO tenant_memberships (id, user_id, tenant_id, role, is_active)"
                    " VALUES (:i, :u, :t, :r, true)"
                ),
                {"i": uuid.uuid4(), "u": ids[user], "t": ids[tenant], "r": role},
            )
    return owner, app_engine, ids


def count(session: Session, table: str, where: str = "true", **params) -> int:
    query = f"SELECT count(*) FROM {table} WHERE {where}"  # noqa: S608 - test-only constants
    return session.execute(text(query), params).scalar_one()


def test_app_role_is_not_privileged_and_not_the_table_owner(world):
    _, app_engine, _ = world
    with app_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles "
                "WHERE rolname = current_user"
            )
        ).one()
        assert tuple(row) == (False, False, False)
        owner = conn.execute(
            text("SELECT tableowner FROM pg_tables WHERE tablename = 'tenant_memberships'")
        ).scalar_one()
        assert owner != "servicehub_app"
        with pytest.raises(DBAPIError):  # not allowed to switch policies off
            conn.execute(text("ALTER TABLE tenant_memberships DISABLE ROW LEVEL SECURITY"))


def test_no_context_means_no_rows_even_though_rows_exist(world):
    owner, app_engine, _ = world
    with owner.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tenant_memberships")).scalar_one() == 4
    with Session(app_engine) as session:
        assert count(session, "tenant_memberships") == 0
        assert count(session, "tenants") == 0


def test_tenant_context_sees_only_its_own_rows_even_when_asking_for_another(world):
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        assert count(session, "tenant_memberships") == 2  # admin A + the shared technician
        assert count(session, "tenant_memberships", "tenant_id = :t", t=ids["tb"]) == 0
        # Active tenants are public marketplace data, so B's row is visible; the suspended one
        # is not; and B's memberships (the private part) stay hidden (asserted above).
        assert count(session, "tenants") == 2
        assert count(session, "tenants", "id = :t", t=ids["tc"]) == 0
        assert count(session, "users") == 4  # users are global identities, not tenant-scoped


def test_cannot_write_into_another_tenant(world):
    owner, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        with pytest.raises(DBAPIError, match="row-level security"):
            session.execute(
                text(
                    "INSERT INTO tenant_memberships (id, user_id, tenant_id, role, is_active)"
                    " VALUES (:i, :u, :t, 'TECHNICIAN', true)"
                ),
                {"i": uuid.uuid4(), "u": ids["ucust"], "t": ids["tb"]},
            )
        session.rollback()


def test_cannot_update_or_delete_another_tenants_rows(world):
    owner, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        updated = session.execute(
            text("UPDATE tenant_memberships SET is_active = false WHERE tenant_id = :t"),
            {"t": ids["tb"]},
        )
        deleted = session.execute(
            text("DELETE FROM tenant_memberships WHERE tenant_id = :t"), {"t": ids["tb"]}
        )
        assert updated.rowcount == 0 and deleted.rowcount == 0
        session.commit()
    with owner.connect() as conn:
        rows = conn.execute(
            text("SELECT count(*) FROM tenant_memberships WHERE tenant_id = :t AND is_active"),
            {"t": ids["tb"]},
        ).scalar_one()
        assert rows == 2  # tenant B untouched


def test_cannot_move_own_row_into_another_tenant(world):
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        with pytest.raises(DBAPIError, match="row-level security"):
            session.execute(
                text("UPDATE tenant_memberships SET tenant_id = :b WHERE user_id = :u"),
                {"b": ids["tb"], "u": ids["ua"]},
            )
        session.rollback()


def test_tenant_admin_cannot_create_or_edit_tenants(world):
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        with pytest.raises(DBAPIError, match="row-level security"):
            session.execute(
                text(
                    "INSERT INTO tenants (id, name, slug, status) VALUES (:i, 'x', 'x', 'active')"
                ),
                {"i": uuid.uuid4()},
            )
        session.rollback()
        renamed = session.execute(text("UPDATE tenants SET name = 'hacked'"))
        assert renamed.rowcount == 0


def test_user_context_sees_only_that_users_own_memberships(world):
    """What login needs: before a tenant is chosen, a user may list their own memberships."""
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["uboth"])
        assert count(session, "tenant_memberships") == 2
        assert count(session, "tenant_memberships", "user_id <> :u", u=ids["uboth"]) == 0
        assert count(session, "tenants") == 2  # both active tenants (their own, and public)
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ucust"])  # a customer belongs to nothing
        assert count(session, "tenant_memberships") == 0
        assert count(session, "tenants") == 2  # active tenants only; the suspended one is hidden
        assert count(session, "tenants", "id = :t", t=ids["tc"]) == 0


def test_platform_context_sees_and_writes_everything(world):
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ucust"], platform=True)
        assert count(session, "tenant_memberships") == 4
        assert count(session, "tenants") == 3
        session.execute(
            text("INSERT INTO tenants (id, name, slug, status) VALUES (:i, 'c', 'c', 'active')"),
            {"i": uuid.uuid4()},
        )
        session.commit()
        assert count(session, "tenants") == 4


def test_context_survives_a_mid_request_commit(world):
    _, app_engine, ids = world
    with Session(app_engine) as session:
        set_rls_context(session, user_id=ids["ua"], tenant_id=ids["ta"])
        assert count(session, "tenant_memberships") == 2
        session.commit()  # services commit mid-request; the next transaction must stay scoped
        assert count(session, "tenant_memberships") == 2
        assert count(session, "tenant_memberships", "tenant_id = :t", t=ids["tb"]) == 0


def test_context_never_leaks_to_the_next_user_of_a_pooled_connection(world):
    _, app_engine, ids = world
    with Session(app_engine) as first:
        set_rls_context(first, user_id=ids["ua"], tenant_id=ids["ta"])
        pid_first = first.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert count(first, "tenant_memberships") == 2
        first.commit()
    with Session(app_engine) as second:  # no context set: must be locked out, not inherit A
        pid_second = second.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert pid_first == pid_second, "test needs the same pooled connection"
        assert second.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() in (
            None,
            "",
        )
        assert count(second, "tenant_memberships") == 0


# ------------------------------- through the real HTTP API --------------------------------------


@pytest.fixture
def pg_client(pg_engines):
    owner, app_engine = pg_engines
    app = create_app()
    factory = sessionmaker(bind=app_engine, autoflush=False, expire_on_commit=False)

    def override():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override

    @app.get("/_test/buggy-unfiltered-members")
    def buggy(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        # A developer "forgot" the tenant filter. Row-level security must still protect us.
        return [str(m.tenant_id) for m in db.execute(select(TenantMembership)).scalars()]

    @app.get("/_test/buggy-unfiltered-tenants")
    def buggy_tenants(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        return [t.slug for t in db.execute(select(Tenant)).scalars()]

    with owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name, is_active,"
                " is_platform_admin) VALUES (:i, 'root@example.com', :p, 'Root', true, true)"
            ),
            {"i": uuid.uuid4(), "p": hash_password(PASSWORD)},
        )
    return TestClient(app, raise_server_exceptions=False)


def _create_tenant(client, headers, slug):
    body = {
        "name": slug.title(),
        "slug": slug,
        "admin_email": f"boss@{slug}.example",
        "admin_full_name": "Boss",
        "admin_password": PASSWORD,
    }
    response = client.post("/api/v1/tenants", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_full_tenant_lifecycle_and_cross_tenant_isolation_over_http(pg_client):
    client = pg_client
    root = auth_header(login(client, "root@example.com").json())
    tenant_a = _create_tenant(client, root, "alpha")
    tenant_b = _create_tenant(client, root, "beta")
    assert {t["slug"] for t in client.get("/api/v1/tenants", headers=root).json()} == {
        "alpha",
        "beta",
    }

    boss_a = auth_header(login(client, "boss@alpha.example").json())
    boss_b = auth_header(login(client, "boss@beta.example").json())
    tech_a = client.post(
        "/api/v1/tenant/members",
        json={
            "email": "t@alpha.example",
            "full_name": "T",
            "password": PASSWORD,
            "role": "TECHNICIAN",
        },
        headers=boss_a,
    )
    tech_b = client.post(
        "/api/v1/tenant/members",
        json={
            "email": "t@beta.example",
            "full_name": "T",
            "password": PASSWORD,
            "role": "TECHNICIAN",
        },
        headers=boss_b,
    )
    assert tech_a.status_code == tech_b.status_code == 201

    emails_a = {m["email"] for m in client.get("/api/v1/tenant/members", headers=boss_a).json()}
    assert emails_a == {"boss@alpha.example", "t@alpha.example"}

    # Tenant A's admin tries to deactivate tenant B's technician: indistinguishable from "missing".
    attack = client.patch(
        f"/api/v1/tenant/members/{tech_b.json()['id']}", json={"is_active": False}, headers=boss_a
    )
    assert attack.status_code == 404
    assert login(client, "t@beta.example").status_code == 200

    # Staff log in with the right tenant context; tenant admins cannot use platform endpoints.
    me = client.get("/api/v1/auth/me", headers=auth_header(login(client, "t@alpha.example").json()))
    assert (me.json()["role"], me.json()["tenant_id"]) == ("TECHNICIAN", tenant_a["id"])
    assert client.get("/api/v1/tenants", headers=boss_a).status_code == 403
    assert tenant_b["id"] != tenant_a["id"]


def test_rls_alone_stops_a_leak_when_the_endpoint_forgets_its_tenant_filter(pg_client):
    client = pg_client
    root = auth_header(login(client, "root@example.com").json())
    tenant_a = _create_tenant(client, root, "alpha")
    tenant_b = _create_tenant(client, root, "beta")
    boss_a = auth_header(login(client, "boss@alpha.example").json())

    leaked = client.get("/_test/buggy-unfiltered-members", headers=boss_a).json()
    assert set(leaked) == {tenant_a["id"]}, "RLS must hide tenant B even with no WHERE clause"
    assert tenant_b["id"] not in leaked
    # Active tenants are public marketplace data, so both are visible by design...
    assert sorted(client.get("/_test/buggy-unfiltered-tenants", headers=boss_a).json()) == [
        "alpha",
        "beta",
    ]
    # ...but once B is suspended, RLS hides it from A even though the endpoint has no filter.
    client.patch(f"/api/v1/tenants/{tenant_b['id']}", json={"status": "suspended"}, headers=root)
    assert client.get("/_test/buggy-unfiltered-tenants", headers=boss_a).json() == ["alpha"]
    # The platform admin legitimately sees both.
    both = client.get("/_test/buggy-unfiltered-tenants", headers=root).json()
    assert sorted(both) == ["alpha", "beta"]


def test_suspended_tenant_is_locked_out_over_http_with_rls(pg_client):
    client = pg_client
    root = auth_header(login(client, "root@example.com").json())
    tenant = _create_tenant(client, root, "gamma")
    boss = auth_header(login(client, "boss@gamma.example").json())
    client.patch(f"/api/v1/tenants/{tenant['id']}", json={"status": "suspended"}, headers=root)
    assert client.get("/api/v1/auth/me", headers=boss).status_code == 401
    assert login(client, "boss@gamma.example", tenant_id=uuid.UUID(tenant["id"])).status_code in (
        401,
        403,
    )
