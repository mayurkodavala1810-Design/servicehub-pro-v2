import pytest

from tests.helpers import auth_header, login, make_membership, make_tenant, make_user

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


def mk_category(client, headers, name="Plumbing"):
    r = client.post(f"{API}/tenant/categories", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def mk_service(client, headers, category_id, name="Tap repair", **extra):
    body = {
        "category_id": category_id,
        "name": name,
        "price_cents": 49900,
        "duration_minutes": 60,
        **extra,
    }
    return client.post(f"{API}/tenant/services", json=body, headers=headers)


def test_admin_creates_category_and_service(client, db):
    _, h = admin_of(client, db, "a", "a@example.com")
    cat = mk_category(client, h)
    r = mk_service(client, h, cat["id"])
    assert r.status_code == 201
    assert r.json()["price_cents"] == 49900 and r.json()["currency"] == "INR"
    assert "tenant_id" not in r.text


def test_duplicate_names_conflict_within_tenant_but_not_across(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    _, hb = admin_of(client, db, "b", "b@example.com")
    mk_category(client, ha)
    dup = client.post(f"{API}/tenant/categories", json={"name": "Plumbing"}, headers=ha)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "category_name_taken"
    assert (
        client.post(f"{API}/tenant/categories", json={"name": "Plumbing"}, headers=hb).status_code
        == 201
    )


def test_tenant_a_cannot_see_or_use_tenant_b_catalog(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    _, hb = admin_of(client, db, "b", "b@example.com")
    cat_b = mk_category(client, hb, "Electrical")
    svc_b = mk_service(client, hb, cat_b["id"]).json()

    assert client.get(f"{API}/tenant/categories", headers=ha).json() == []
    assert client.get(f"{API}/tenant/services", headers=ha).json() == []
    # A cannot attach a service to B's category, nor edit B's rows.
    assert mk_service(client, ha, cat_b["id"]).status_code == 404
    assert (
        client.patch(
            f"{API}/tenant/services/{svc_b['id']}", json={"name": "x"}, headers=ha
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{API}/tenant/categories/{cat_b['id']}", json={"name": "x"}, headers=ha
        ).status_code
        == 404
    )


def test_validation_rejects_bad_money_and_duration(client, db):
    _, h = admin_of(client, db, "a", "a@example.com")
    cat = mk_category(client, h)
    assert mk_service(client, h, cat["id"], price_cents=-1).status_code == 422
    assert mk_service(client, h, cat["id"], price_cents=10**12).status_code == 422
    assert mk_service(client, h, cat["id"], duration_minutes=0).status_code == 422
    assert mk_service(client, h, cat["id"], currency="rupees").status_code == 422
    assert mk_service(client, h, cat["id"], name="   ").status_code == 422


def test_only_tenant_admins_manage_catalog(client, db):
    tenant, _ = admin_of(client, db, "a", "a@example.com")
    tech = make_user(db, "t@example.com")
    make_membership(db, tech, tenant, "TECHNICIAN")
    th = auth_header(login(client, "t@example.com").json())
    make_user(db, "c@example.com")
    ch = auth_header(login(client, "c@example.com").json())
    for h in (th, ch):
        assert client.get(f"{API}/tenant/services", headers=h).status_code == 403
        assert (
            client.post(f"{API}/tenant/categories", json={"name": "x"}, headers=h).status_code
            == 403
        )
    assert client.get(f"{API}/tenant/services").status_code == 401


def test_public_catalog_shows_only_active_listings_without_login(client, db):
    _, h = admin_of(client, db, "a", "a@example.com")
    cat = mk_category(client, h)
    live = mk_service(client, h, cat["id"], name="Live").json()
    hidden = mk_service(client, h, cat["id"], name="Hidden").json()
    client.patch(f"{API}/tenant/services/{hidden['id']}", json={"is_active": False}, headers=h)

    r = client.get(f"{API}/catalog/services")
    assert r.status_code == 200
    names = [s["name"] for s in r.json()]
    assert names == ["Live"]
    assert r.json()[0]["tenant"]["slug"] == "a"
    assert client.get(f"{API}/catalog/services/{live['id']}").status_code == 200
    assert client.get(f"{API}/catalog/services/{hidden['id']}").status_code == 404


def test_public_catalog_hides_inactive_category_and_suspended_tenant(client, db):
    ta, ha = admin_of(client, db, "a", "a@example.com")
    tb, hb = admin_of(client, db, "b", "b@example.com")
    cat_a = mk_category(client, ha)
    cat_b = mk_category(client, hb)
    mk_service(client, ha, cat_a["id"], name="A-svc")
    mk_service(client, hb, cat_b["id"], name="B-svc")
    assert sorted(s["name"] for s in client.get(f"{API}/catalog/services").json()) == [
        "A-svc",
        "B-svc",
    ]
    client.patch(f"{API}/tenant/categories/{cat_a['id']}", json={"is_active": False}, headers=ha)
    tb.status = "suspended"
    db.commit()
    assert client.get(f"{API}/catalog/services").json() == []


def test_public_search_filters_and_escapes_wildcards(client, db):
    _, ha = admin_of(client, db, "a", "a@example.com")
    _, hb = admin_of(client, db, "b", "b@example.com")
    ca, cb = mk_category(client, ha), mk_category(client, hb)
    mk_service(client, ha, ca["id"], name="Tap repair")
    mk_service(client, ha, ca["id"], name="100% clean")
    mk_service(client, hb, cb["id"], name="Wiring")
    assert [s["name"] for s in client.get(f"{API}/catalog/services?q=tap").json()] == ["Tap repair"]
    assert [s["name"] for s in client.get(f"{API}/catalog/services?q=%25").json()] == ["100% clean"]
    assert [s["name"] for s in client.get(f"{API}/catalog/services?tenant=b").json()] == ["Wiring"]
    assert client.get(f"{API}/catalog/services?limit=1").json().__len__() == 1
    assert client.get(f"{API}/catalog/services?limit=1000").status_code == 422
