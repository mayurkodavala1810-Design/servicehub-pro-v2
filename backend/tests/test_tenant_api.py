import pytest

from tests.helpers import PASSWORD, auth_header, login, make_membership, make_tenant, make_user

NEW_TENANT = {
    "name": "Acme Plumbing",
    "slug": "acme-plumbing",
    "admin_email": "boss@acme.example",
    "admin_full_name": "Acme Boss",
    "admin_password": PASSWORD,
}


@pytest.fixture
def db(sqlite_session_factory):
    session = sqlite_session_factory()
    yield session
    session.close()


def platform_headers(client, db):
    make_user(db, "root@example.com", platform_admin=True)
    return auth_header(login(client, "root@example.com").json())


def test_platform_admin_creates_tenant_with_working_admin(client, db):
    headers = platform_headers(client, db)
    response = client.post("/api/v1/tenants", json=NEW_TENANT, headers=headers)
    assert response.status_code == 201
    tenant = response.json()
    assert tenant["slug"] == "acme-plumbing" and tenant["status"] == "active"
    assert "password" not in response.text

    boss = login(client, "boss@acme.example")
    assert boss.status_code == 200
    me = client.get("/api/v1/auth/me", headers=auth_header(boss.json())).json()
    assert (me["role"], me["tenant_id"]) == ("TENANT_ADMIN", tenant["id"])


def test_non_platform_users_cannot_manage_tenants(client, db):
    make_user(db, "cust@example.com")
    cust = auth_header(login(client, "cust@example.com").json())
    assert client.post("/api/v1/tenants", json=NEW_TENANT, headers=cust).status_code == 403
    assert client.get("/api/v1/tenants", headers=cust).status_code == 403
    assert client.get("/api/v1/tenants").status_code == 401

    user, tenant = make_user(db, "admin@example.com"), make_tenant(db, "t1")
    make_membership(db, user, tenant, "TENANT_ADMIN")
    admin = auth_header(login(client, "admin@example.com").json())
    assert client.get("/api/v1/tenants", headers=admin).status_code == 403
    assert (
        client.patch(
            f"/api/v1/tenants/{tenant.id}", json={"status": "suspended"}, headers=admin
        ).status_code
        == 403
    )


def test_duplicate_slug_and_admin_email_are_conflicts_and_leave_no_orphans(client, db):
    headers = platform_headers(client, db)
    assert client.post("/api/v1/tenants", json=NEW_TENANT, headers=headers).status_code == 201
    same_slug = {**NEW_TENANT, "admin_email": "other@acme.example"}
    assert client.post("/api/v1/tenants", json=same_slug, headers=headers).status_code == 409
    same_email = {**NEW_TENANT, "slug": "second"}
    assert client.post("/api/v1/tenants", json=same_email, headers=headers).status_code == 409
    slugs = [t["slug"] for t in client.get("/api/v1/tenants", headers=headers).json()]
    assert slugs == ["acme-plumbing"]  # the failed attempt did not leave a half-created tenant


@pytest.mark.parametrize("slug", ["Has Caps", "-leading", "trailing-", "a", "under_score"])
def test_invalid_slugs_are_rejected(client, db, slug):
    headers = platform_headers(client, db)
    response = client.post("/api/v1/tenants", json={**NEW_TENANT, "slug": slug}, headers=headers)
    assert response.status_code == 422


def test_suspending_a_tenant_locks_out_its_staff(client, db):
    headers = platform_headers(client, db)
    tenant = client.post("/api/v1/tenants", json=NEW_TENANT, headers=headers).json()
    boss = login(client, "boss@acme.example").json()
    suspended = client.patch(
        f"/api/v1/tenants/{tenant['id']}", json={"status": "suspended"}, headers=headers
    )
    assert suspended.json()["status"] == "suspended"
    assert client.get("/api/v1/auth/me", headers=auth_header(boss)).status_code == 401
    # Reactivating restores access for the same user.
    client.patch(f"/api/v1/tenants/{tenant['id']}", json={"status": "active"}, headers=headers)
    assert login(client, "boss@acme.example").status_code == 200


def test_get_unknown_tenant_is_404(client, db):
    headers = platform_headers(client, db)
    response = client.get("/api/v1/tenants/00000000-0000-0000-0000-000000000000", headers=headers)
    assert response.status_code == 404


def test_list_tenants_paginates(client, db):
    headers = platform_headers(client, db)
    for i in range(3):
        body = {**NEW_TENANT, "slug": f"co-{i}", "admin_email": f"a{i}@x.example"}
        client.post("/api/v1/tenants", json=body, headers=headers)
    everything = client.get("/api/v1/tenants?limit=100", headers=headers).json()
    page = client.get("/api/v1/tenants?limit=2&offset=1", headers=headers).json()
    assert len(everything) == 3
    assert page == everything[1:3]  # same stable ordering, no gaps or repeats between pages
    assert client.get("/api/v1/tenants?limit=1000", headers=headers).status_code == 422
