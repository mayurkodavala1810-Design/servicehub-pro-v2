import pytest

from tests.helpers import PASSWORD, auth_header, login, make_membership, make_tenant, make_user

API = "/api/v1"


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


def hire(client, headers, email="tech@example.com"):
    r = client.post(
        f"{API}/tenant/members",
        json={"email": email, "full_name": "T", "password": PASSWORD, "role": "TECHNICIAN"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return auth_header(login(client, email).json())


def tech_id_of(client, headers, email="tech@example.com"):
    return next(
        t["id"]
        for t in client.get(f"{API}/tenant/technicians", headers=headers).json()
        if t["email"] == email
    )


def test_creating_a_technician_member_creates_a_pending_profile(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    th = hire(client, ha)
    me = client.get(f"{API}/technician/me", headers=th)
    assert me.status_code == 200
    assert me.json()["verification_status"] == "pending" and me.json()["category_ids"] == []


def test_technician_edits_own_profile_but_cannot_verify_self(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    th = hire(client, ha)
    ok = client.patch(
        f"{API}/technician/me", json={"phone": "+91 98765 43210", "bio": "hi"}, headers=th
    )
    assert ok.status_code == 200 and ok.json()["bio"] == "hi"
    bad = client.patch(f"{API}/technician/me", json={"verification_status": "verified"}, headers=th)
    assert bad.status_code == 422
    assert client.get(f"{API}/technician/me", headers=th).json()["verification_status"] == "pending"
    assert (
        client.patch(f"{API}/technician/me", json={"phone": "abc"}, headers=th).status_code == 422
    )


def test_admin_verifies_and_assigns_skills_same_tenant_only(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    _, hb = admin_of(client, db, "b", "b@example.com")
    hire(client, ha)
    tid = tech_id_of(client, ha)
    cat_a = client.post(f"{API}/tenant/categories", json={"name": "Plumbing"}, headers=ha).json()
    cat_b = client.post(f"{API}/tenant/categories", json={"name": "Wiring"}, headers=hb).json()

    r = client.patch(
        f"{API}/tenant/technicians/{tid}", json={"verification_status": "verified"}, headers=ha
    )
    assert r.json()["verification_status"] == "verified"
    r = client.put(
        f"{API}/tenant/technicians/{tid}/skills", json={"category_ids": [cat_a["id"]]}, headers=ha
    )
    assert r.status_code == 200 and r.json()["category_ids"] == [cat_a["id"]]
    # Another tenant's category is rejected, and the earlier skills are left untouched.
    r = client.put(
        f"{API}/tenant/technicians/{tid}/skills", json={"category_ids": [cat_b["id"]]}, headers=ha
    )
    assert r.status_code == 404
    assert client.get(f"{API}/tenant/technicians/{tid}", headers=ha).json()["category_ids"] == [
        cat_a["id"]
    ]
    # Clearing works.
    r = client.put(f"{API}/tenant/technicians/{tid}/skills", json={"category_ids": []}, headers=ha)
    assert r.json()["category_ids"] == []


def test_tenant_b_admin_cannot_touch_tenant_a_technician(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    _, hb = admin_of(client, db, "b", "b@example.com")
    hire(client, ha)
    tid = tech_id_of(client, ha)
    assert client.get(f"{API}/tenant/technicians", headers=hb).json() == []
    assert client.get(f"{API}/tenant/technicians/{tid}", headers=hb).status_code == 404
    assert (
        client.patch(
            f"{API}/tenant/technicians/{tid}", json={"verification_status": "verified"}, headers=hb
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"{API}/tenant/technicians/{tid}/skills", json={"category_ids": []}, headers=hb
        ).status_code
        == 404
    )


def test_technician_endpoints_are_role_restricted(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    th = hire(client, ha)
    make_user(db, "c@example.com")
    ch = auth_header(login(client, "c@example.com").json())
    assert client.get(f"{API}/technician/me", headers=ch).status_code == 403
    assert client.get(f"{API}/technician/me", headers=ha).status_code == 403
    assert client.get(f"{API}/tenant/technicians", headers=th).status_code == 403
    assert client.get(f"{API}/tenant/technicians", headers=ch).status_code == 403
    assert client.get(f"{API}/technician/me").status_code == 401


ADDR = {
    "label": "Home",
    "line1": "1 MG Road",
    "city": "Ahmedabad",
    "state": "Gujarat",
    "postal_code": "380001",
}


def customer(client, db, email):
    make_user(db, email)
    return auth_header(login(client, email).json())


def test_customer_manages_own_addresses_only(client, db):
    c1, c2 = customer(client, db, "c1@example.com"), customer(client, db, "c2@example.com")
    created = client.post(f"{API}/addresses", json=ADDR, headers=c1)
    assert created.status_code == 201 and created.json()["country"] == "IN"
    aid = created.json()["id"]
    assert len(client.get(f"{API}/addresses", headers=c1).json()) == 1
    assert client.get(f"{API}/addresses", headers=c2).json() == []
    assert client.delete(f"{API}/addresses/{aid}", headers=c2).status_code == 404
    assert len(client.get(f"{API}/addresses", headers=c1).json()) == 1
    assert client.delete(f"{API}/addresses/{aid}", headers=c1).status_code == 204
    assert client.get(f"{API}/addresses", headers=c1).json() == []


def test_address_validation_limit_and_roles(client, db):
    c = customer(client, db, "c@example.com")
    assert (
        client.post(f"{API}/addresses", json={**ADDR, "user_id": "x"}, headers=c).status_code == 422
    )
    assert client.post(f"{API}/addresses", json={**ADDR, "line1": ""}, headers=c).status_code == 422
    assert (
        client.post(f"{API}/addresses", json={**ADDR, "country": "india"}, headers=c).status_code
        == 422
    )
    for _ in range(10):
        assert client.post(f"{API}/addresses", json=ADDR, headers=c).status_code == 201
    over = client.post(f"{API}/addresses", json=ADDR, headers=c)
    assert over.status_code == 409 and over.json()["error"]["code"] == "address_limit_reached"
    _, ha = admin_of(client, db, "a", "a@example.com")
    assert client.post(f"{API}/addresses", json=ADDR, headers=ha).status_code == 403
    assert client.get(f"{API}/addresses").status_code == 401
