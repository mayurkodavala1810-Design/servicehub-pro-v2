"""Row-level security for the Phase 5A tables, on REAL PostgreSQL as the restricted app role.

Setup goes through the owner connection (superuser, bypasses RLS). Every isolation assertion is
made through the application role.
"""

import uuid

import pytest
from fastapi import Depends
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.rls import set_rls_context
from app.db.session import get_db
from app.modules.addresses.models import Address
from app.modules.auth.dependencies import Principal, get_principal
from app.modules.catalog.models import Service
from tests.helpers import auth_header, login
from tests.test_rls_postgres import _create_tenant, count, pg_client, world  # noqa: F401


@pytest.fixture
def shop(world):  # noqa: F811
    """world + catalog rows in both active tenants, an inactive row, a suspended tenant's row."""
    owner, app_engine, ids = world
    for key in (
        "ca",
        "cb",
        "cb_off",
        "cc",
        "sa",
        "sb",
        "sb_off",
        "sa_in_off_cat",
        "sc",
        "tech_a",
        "tech_b",
        "addr_cust",
        "addr_both",
    ):
        ids[key] = uuid.uuid4()
    with owner.begin() as conn:
        cats = (
            ("ca", "ta", "Plumbing", True),
            ("cb", "tb", "Wiring", True),
            ("cb_off", "tb", "Retired", False),
            ("cc", "tc", "Gardening", True),
        )
        for key, tenant, name, active in cats:
            conn.execute(
                text(
                    "INSERT INTO service_categories (id, tenant_id, name, is_active)"
                    " VALUES (:i, :t, :n, :a)"
                ),
                {"i": ids[key], "t": ids[tenant], "n": name, "a": active},
            )
        svcs = (
            ("sa", "ta", "ca", "Tap repair", True),
            ("sb", "tb", "cb", "Fan install", True),
            ("sb_off", "tb", "cb", "Old offer", False),
            ("sa_in_off_cat", "tb", "cb_off", "In retired category", True),
            ("sc", "tc", "cc", "Lawn mowing", True),
        )
        for key, tenant, cat, name, active in svcs:
            conn.execute(
                text(
                    "INSERT INTO services (id, tenant_id, category_id, name, price_cents,"
                    " currency, duration_minutes, is_active)"
                    " VALUES (:i, :t, :c, :n, 1000, 'INR', 30, :a)"
                ),
                {"i": ids[key], "t": ids[tenant], "c": ids[cat], "n": name, "a": active},
            )
        for key, tenant in (("tech_a", "ta"), ("tech_b", "tb")):
            conn.execute(
                text(
                    "INSERT INTO technicians (id, tenant_id, user_id, is_available,"
                    " verification_status) VALUES (:i, :t, :u, true, 'pending')"
                ),
                {"i": ids[key], "t": ids[tenant], "u": ids["uboth"]},
            )
        for key, user in (("addr_cust", "ucust"), ("addr_both", "uboth")):
            conn.execute(
                text(
                    "INSERT INTO addresses (id, user_id, label, line1, city, state,"
                    " postal_code, country)"
                    " VALUES (:i, :u, 'Home', '1 Rd', 'X', 'Y', '380001', 'IN')"
                ),
                {"i": ids[key], "u": ids[user]},
            )
    return owner, app_engine, ids


def names(session, table="services"):
    query = f"SELECT name FROM {table} ORDER BY name"  # noqa: S608 - test-only constants
    return [r[0] for r in session.execute(text(query))]


# ----------------------------------- catalog ----------------------------------------------------


def test_no_context_sees_no_catalog_technicians_or_addresses(shop):
    _, app_engine, _ = shop
    with Session(app_engine) as s:
        for table in (
            "service_categories",
            "services",
            "technicians",
            "technician_skills",
            "addresses",
        ):
            assert count(s, table) == 0, table


def test_tenant_admin_sees_own_inactive_rows_that_other_tenants_cannot(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ub"], tenant_id=ids["tb"])
        # own rows incl. inactive ones, plus tenant A's active listing (public marketplace)
        assert names(s) == ["Fan install", "In retired category", "Old offer", "Tap repair"]
        assert names(s, "service_categories") == ["Plumbing", "Retired", "Wiring"]


def test_signed_in_user_sees_other_tenants_only_active_listings(shop):
    """Marketplace rule: other tenants' ACTIVE services are visible, nothing else is."""
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ua"], tenant_id=ids["ta"])
        # own: Tap repair. Tenant B: only the active service in an active category.
        assert names(s) == ["Fan install", "Tap repair"]
        assert names(s, "service_categories") == ["Plumbing", "Wiring"]
        # suspended tenant C and B's inactive rows are invisible
        assert count(s, "services", "tenant_id = :t", t=ids["tc"]) == 0
        assert count(s, "services", "is_active = false") == 0
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"])
        assert names(s) == ["Fan install", "Tap repair"]


def test_public_read_context_sees_only_active_listings(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, public_read=True)
        assert names(s) == ["Fan install", "Tap repair"]
        assert count(s, "tenants") == 2  # active tenants only
        # Public read grants NOTHING private.
        for table in (
            "technicians",
            "technician_skills",
            "addresses",
            "tenant_memberships",
            "refresh_tokens",
        ):
            assert count(s, table) == 0, table


def test_public_read_flag_cannot_write_anything(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, public_read=True)
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(
                text("INSERT INTO service_categories (id, tenant_id, name) VALUES (:i, :t, 'x')"),
                {"i": uuid.uuid4(), "t": ids["ta"]},
            )
    with Session(app_engine) as s:
        set_rls_context(s, public_read=True)
        assert s.execute(text("UPDATE services SET name = 'hacked'")).rowcount == 0
        assert s.execute(text("DELETE FROM services")).rowcount == 0


def test_cannot_write_catalog_into_another_tenant_even_as_platform_admin(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ua"], tenant_id=ids["ta"])
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(
                text("INSERT INTO service_categories (id, tenant_id, name) VALUES (:i, :t, 'x')"),
                {"i": uuid.uuid4(), "t": ids["tb"]},
            )
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ua"], tenant_id=ids["ta"])
        assert s.execute(text("UPDATE services SET name = 'hacked'")).rowcount == 1  # only A's row
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"], platform=True)
        assert count(s, "services") == 5  # platform can read everything...
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(
                text("INSERT INTO service_categories (id, tenant_id, name) VALUES (:i, :t, 'x')"),
                {"i": uuid.uuid4(), "t": ids["ta"]},
            )  # ...but business data is written only inside a tenant


def test_database_rejects_service_pointing_at_another_tenants_category(shop):
    owner, _, ids = shop  # even the superuser owner connection cannot create a cross-tenant link
    with pytest.raises(IntegrityError), owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO services (id, tenant_id, category_id, name, price_cents, currency,"
                " duration_minutes) VALUES (:i, :t, :c, 'x', 1, 'INR', 10)"
            ),
            {"i": uuid.uuid4(), "t": ids["ta"], "c": ids["cb"]},
        )


def test_database_rejects_negative_price_and_zero_duration(shop):
    owner, _, ids = shop
    for price, duration in ((-1, 10), (1, 0)):
        with pytest.raises(IntegrityError), owner.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO services (id, tenant_id, category_id, name, price_cents,"
                    " currency, duration_minutes) VALUES (:i, :t, :c, 'x', :p, 'INR', :d)"
                ),
                {"i": uuid.uuid4(), "t": ids["ta"], "c": ids["ca"], "p": price, "d": duration},
            )


# ----------------------------------- technicians ------------------------------------------------


def test_technicians_are_visible_only_inside_their_own_tenant(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ua"], tenant_id=ids["ta"])
        assert count(s, "technicians") == 1
        assert count(s, "technicians", "tenant_id = :t", t=ids["tb"]) == 0
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["uboth"])  # their own user context, no tenant chosen
        assert count(s, "technicians") == 0
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"], platform=True)
        assert count(s, "technicians") == 2  # platform may read
        assert s.execute(text("UPDATE technicians SET bio = 'x'")).rowcount == 0  # not write


def test_technician_skill_cannot_cross_tenants(shop):
    owner, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ua"], tenant_id=ids["ta"])
        s.execute(
            text(
                "INSERT INTO technician_skills (tenant_id, technician_id, category_id)"
                " VALUES (:t, :tech, :c)"
            ),
            {"t": ids["ta"], "tech": ids["tech_a"], "c": ids["ca"]},
        )
        s.commit()
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ub"], tenant_id=ids["tb"])
        assert count(s, "technician_skills") == 0
    # A's technician + B's category: rejected by the composite foreign key, even for the owner.
    with pytest.raises(IntegrityError), owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO technician_skills (tenant_id, technician_id, category_id)"
                " VALUES (:t, :tech, :c)"
            ),
            {"t": ids["ta"], "tech": ids["tech_a"], "c": ids["cb"]},
        )


# ----------------------------------- addresses --------------------------------------------------


def test_addresses_are_visible_only_to_their_owner(shop):
    _, app_engine, ids = shop
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"])
        assert count(s, "addresses") == 1
        assert count(s, "addresses", "user_id <> :u", u=ids["ucust"]) == 0
    # Nobody else: not a tenant admin, not even a platform admin, not the public flag.
    for kwargs in (
        {"user_id": ids["ua"], "tenant_id": ids["ta"]},
        {"user_id": ids["uboth"], "tenant_id": ids["ta"]},
        {"user_id": ids["ua"], "platform": True},
        {"public_read": True},
    ):
        with Session(app_engine) as s:
            set_rls_context(s, **kwargs)
            assert count(s, "addresses", "user_id = :u", u=ids["ucust"]) == 0, kwargs


def test_cannot_create_or_edit_an_address_for_someone_else(shop):
    _, app_engine, ids = shop
    insert = text(
        "INSERT INTO addresses (id, user_id, label, line1, city, state, postal_code, country)"
        " VALUES (:i, :u, 'x', 'x', 'x', 'x', '380001', 'IN')"
    )
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"])
        with pytest.raises(DBAPIError, match="row-level security"):
            s.execute(insert, {"i": uuid.uuid4(), "u": ids["uboth"]})
    with Session(app_engine) as s:
        set_rls_context(s, user_id=ids["ucust"])
        assert s.execute(text("UPDATE addresses SET city = 'hacked'")).rowcount == 1  # own only
        assert s.execute(text("DELETE FROM addresses")).rowcount == 1


# ----------------------------------- through the real HTTP stack --------------------------------


def test_rls_alone_protects_new_tables_when_endpoints_forget_their_filters(pg_client):  # noqa: F811
    client = pg_client

    @client.app.get("/_test/buggy-unfiltered-services")
    def buggy_services(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        return [s.name for s in db.execute(select(Service)).scalars()]

    @client.app.get("/_test/buggy-unfiltered-addresses")
    def buggy_addresses(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        return [str(a.user_id) for a in db.execute(select(Address)).scalars()]

    root = auth_header(login(client, "root@example.com").json())
    _create_tenant(client, root, "alpha")
    _create_tenant(client, root, "beta")
    boss_a = auth_header(login(client, "boss@alpha.example").json())
    boss_b = auth_header(login(client, "boss@beta.example").json())

    cat_b = client.post("/api/v1/tenant/categories", json={"name": "Wiring"}, headers=boss_b).json()
    for name in ("Fan install", "Draft offer"):
        client.post(
            "/api/v1/tenant/services",
            json={
                "category_id": cat_b["id"],
                "name": name,
                "price_cents": 100,
                "duration_minutes": 30,
            },
            headers=boss_b,
        )
    draft = next(
        s
        for s in client.get("/api/v1/tenant/services", headers=boss_b).json()
        if s["name"] == "Draft offer"
    )
    client.patch(
        f"/api/v1/tenant/services/{draft['id']}", json={"is_active": False}, headers=boss_b
    )

    # Tenant A's unfiltered query sees B's published listing but never B's draft.
    assert client.get("/_test/buggy-unfiltered-services", headers=boss_a).json() == ["Fan install"]
    # Anonymous marketplace over real HTTP + real RLS.
    public = client.get("/api/v1/catalog/services")
    assert public.status_code == 200 and [s["name"] for s in public.json()] == ["Fan install"]
    assert client.get(f"/api/v1/catalog/services/{draft['id']}").status_code == 404

    # Addresses: one customer's unfiltered query never returns another customer's rows.
    for email in ("c1@example.com", "c2@example.com"):
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "full_name": "C", "password": "correct-horse-battery"},
            ).status_code
            == 201
        )
    c1 = auth_header(login(client, "c1@example.com").json())
    c2 = auth_header(login(client, "c2@example.com").json())
    addr = {"label": "Home", "line1": "1 Rd", "city": "X", "state": "Y", "postal_code": "380001"}
    assert client.post("/api/v1/addresses", json=addr, headers=c1).status_code == 201
    mine = client.get("/_test/buggy-unfiltered-addresses", headers=c1).json()
    assert len(mine) == 1
    assert client.get("/_test/buggy-unfiltered-addresses", headers=c2).json() == []
    assert client.get("/_test/buggy-unfiltered-addresses", headers=boss_a).json() == []
