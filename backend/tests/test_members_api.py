import pytest

from tests.helpers import PASSWORD, auth_header, login, make_membership, make_tenant, make_user


@pytest.fixture
def db(sqlite_session_factory):
    session = sqlite_session_factory()
    yield session
    session.close()


def admin_of(client, db, slug, email):
    tenant = make_tenant(db, slug)
    user = make_user(db, email)
    make_membership(db, user, tenant, "TENANT_ADMIN")
    return tenant, auth_header(login(client, email).json())


def new_member(email="tech@example.com", role="TECHNICIAN", **extra):
    return {"email": email, "full_name": "Tech Nician", "password": PASSWORD, "role": role, **extra}


def test_tenant_admin_creates_technician_who_can_log_in(client, db):
    tenant, headers = admin_of(client, db, "a", "admin-a@example.com")
    response = client.post("/api/v1/tenant/members", json=new_member(), headers=headers)
    assert response.status_code == 201
    assert response.json()["role"] == "TECHNICIAN" and response.json()["is_active"] is True
    assert "password" not in response.text

    tech = login(client, "tech@example.com")
    assert tech.status_code == 200
    me = client.get("/api/v1/auth/me", headers=auth_header(tech.json())).json()
    assert (me["role"], me["tenant_id"]) == ("TECHNICIAN", str(tenant.id))


def test_client_supplied_tenant_id_cannot_place_staff_in_another_tenant(client, db):
    tenant_a, headers_a = admin_of(client, db, "a", "admin-a@example.com")
    tenant_b = make_tenant(db, "b")
    body = new_member(tenant_id=str(tenant_b.id))
    created = client.post("/api/v1/tenant/members", json=body, headers=headers_a)
    assert created.status_code == 201
    tech = login(client, "tech@example.com").json()
    me = client.get("/api/v1/auth/me", headers=auth_header(tech)).json()
    assert me["tenant_id"] == str(tenant_a.id)  # landed in the admin's tenant, not B


def test_only_tenant_admins_can_manage_staff(client, db):
    tenant, _ = admin_of(client, db, "a", "admin-a@example.com")
    tech = make_user(db, "t@example.com")
    make_membership(db, tech, tenant, "TECHNICIAN")
    tech_headers = auth_header(login(client, "t@example.com").json())
    assert client.get("/api/v1/tenant/members", headers=tech_headers).status_code == 403
    assert (
        client.post("/api/v1/tenant/members", json=new_member(), headers=tech_headers).status_code
        == 403
    )
    make_user(db, "c@example.com")
    cust = auth_header(login(client, "c@example.com").json())
    assert client.get("/api/v1/tenant/members", headers=cust).status_code == 403
    assert client.get("/api/v1/tenant/members").status_code == 401


def test_cannot_create_a_platform_admin_or_customer_role_via_members(client, db):
    _, headers = admin_of(client, db, "a", "admin-a@example.com")
    for role in ("PLATFORM_ADMIN", "CUSTOMER"):
        response = client.post(
            "/api/v1/tenant/members", json=new_member(role=role), headers=headers
        )
        assert response.status_code == 422


def test_duplicate_email_is_a_conflict(client, db):
    _, headers = admin_of(client, db, "a", "admin-a@example.com")
    assert (
        client.post("/api/v1/tenant/members", json=new_member(), headers=headers).status_code == 201
    )
    assert (
        client.post("/api/v1/tenant/members", json=new_member(), headers=headers).status_code == 409
    )


def test_list_shows_only_own_tenants_members(client, db):
    _, headers_a = admin_of(client, db, "a", "admin-a@example.com")
    _, headers_b = admin_of(client, db, "b", "admin-b@example.com")
    client.post("/api/v1/tenant/members", json=new_member("a-tech@example.com"), headers=headers_a)
    client.post("/api/v1/tenant/members", json=new_member("b-tech@example.com"), headers=headers_b)
    emails_a = {m["email"] for m in client.get("/api/v1/tenant/members", headers=headers_a).json()}
    emails_b = {m["email"] for m in client.get("/api/v1/tenant/members", headers=headers_b).json()}
    assert emails_a == {"admin-a@example.com", "a-tech@example.com"}
    assert emails_b == {"admin-b@example.com", "b-tech@example.com"}


def test_admin_cannot_modify_another_tenants_member(client, db):
    _, headers_a = admin_of(client, db, "a", "admin-a@example.com")
    _, headers_b = admin_of(client, db, "b", "admin-b@example.com")
    b_member = client.post(
        "/api/v1/tenant/members", json=new_member("b-tech@example.com"), headers=headers_b
    ).json()
    attack = client.patch(
        f"/api/v1/tenant/members/{b_member['id']}", json={"is_active": False}, headers=headers_a
    )
    assert attack.status_code == 404  # indistinguishable from "does not exist"
    assert login(client, "b-tech@example.com").status_code == 200  # B's technician unaffected


def test_deactivating_a_member_locks_them_out_and_self_deactivation_is_blocked(client, db):
    _, headers = admin_of(client, db, "a", "admin-a@example.com")
    member = client.post("/api/v1/tenant/members", json=new_member(), headers=headers).json()
    tech_tokens = login(client, "tech@example.com").json()
    off = client.patch(
        f"/api/v1/tenant/members/{member['id']}", json={"is_active": False}, headers=headers
    )
    assert off.json()["is_active"] is False
    assert client.get("/api/v1/auth/me", headers=auth_header(tech_tokens)).status_code == 401

    mine = next(
        m
        for m in client.get("/api/v1/tenant/members", headers=headers).json()
        if m["email"] == "admin-a@example.com"
    )
    blocked = client.patch(
        f"/api/v1/tenant/members/{mine['id']}", json={"is_active": False}, headers=headers
    )
    assert blocked.status_code == 409
