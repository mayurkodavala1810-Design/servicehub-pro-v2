from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers import PASSWORD, auth_header, login, make_membership, make_tenant, make_user

API = "/api/v1"
ADDR = {
    "label": "Home",
    "line1": "1 MG Road",
    "city": "Ahmedabad",
    "state": "Gujarat",
    "postal_code": "380001",
}


@pytest.fixture
def db(sqlite_session_factory):
    session = sqlite_session_factory()
    yield session
    session.close()


def when(days=2):
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


class Shop:
    """One company with an admin, a verified skilled technician, a service; plus customers."""

    def __init__(self, client, db, slug="a"):
        self.client, self.db, self.slug = client, db, slug
        self.tenant = make_tenant(db, slug)
        admin = make_user(db, f"admin-{slug}@example.com")
        make_membership(db, admin, self.tenant, "TENANT_ADMIN")
        self.admin = auth_header(login(client, f"admin-{slug}@example.com").json())
        cat = client.post(f"{API}/tenant/categories", json={"name": "Plumbing"}, headers=self.admin)
        self.category = cat.json()
        svc = client.post(
            f"{API}/tenant/services",
            json={
                "category_id": self.category["id"],
                "name": "Tap repair",
                "price_cents": 49900,
                "duration_minutes": 60,
            },
            headers=self.admin,
        )
        self.service = svc.json()
        self.tech, self.tech_id = self.hire(f"tech1-{slug}@example.com")

    def hire(self, email, *, verified=True, skill=True, available=True):
        c = self.client
        r = c.post(
            f"{API}/tenant/members",
            json={"email": email, "full_name": "Tech", "password": PASSWORD, "role": "TECHNICIAN"},
            headers=self.admin,
        )
        assert r.status_code == 201, r.text
        techs = c.get(f"{API}/tenant/technicians", headers=self.admin).json()
        tid = next(t["id"] for t in techs if t["email"] == email)
        if verified:
            c.patch(
                f"{API}/tenant/technicians/{tid}",
                json={"verification_status": "verified"},
                headers=self.admin,
            )
        if not available:
            c.patch(
                f"{API}/tenant/technicians/{tid}", json={"is_available": False}, headers=self.admin
            )
        if skill:
            c.put(
                f"{API}/tenant/technicians/{tid}/skills",
                json={"category_ids": [self.category["id"]]},
                headers=self.admin,
            )
        return auth_header(login(c, email).json()), tid


def customer(client, db, email="c1@example.com"):
    make_user(db, email)
    headers = auth_header(login(client, email).json())
    addr = client.post(f"{API}/addresses", json=ADDR, headers=headers).json()
    return headers, addr["id"]


def book(client, shop, cust, address_id, **extra):
    body = {
        "service_id": shop.service["id"],
        "address_id": address_id,
        "scheduled_at": when(),
        **extra,
    }
    return client.post(f"{API}/bookings", json=body, headers=cust)


def admin_post(client, shop, bid, action, **body):
    return client.post(
        f"{API}/tenant/bookings/{bid}/{action}", json=body or None, headers=shop.admin
    )


def job_post(client, tech, bid, action):
    return client.post(f"{API}/technician/jobs/{bid}/{action}", headers=tech)


def ready_job(client, shop, cust, addr):
    """A booking that is ASSIGNED to shop.tech."""
    bid = book(client, shop, cust, addr).json()["id"]
    assert admin_post(client, shop, bid, "confirm").status_code == 200
    assert admin_post(client, shop, bid, "assign", technician_id=shop.tech_id).status_code == 200
    return bid


# ----------------------------------- happy path -------------------------------------------------


def test_full_life_cycle_with_history(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    created = book(client, shop, cust, addr, notes="Leaking tap")
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "PENDING" and body["price_cents"] == 49900
    assert body["tenant_id"] == str(shop.tenant.id) and body["technician_assigned"] is False
    bid = body["id"]

    assert admin_post(client, shop, bid, "confirm").json()["status"] == "CONFIRMED"
    assigned = admin_post(client, shop, bid, "assign", technician_id=shop.tech_id).json()
    assert assigned["status"] == "ASSIGNED" and assigned["technician_id"] == shop.tech_id
    assert job_post(client, shop.tech, bid, "accept").json()["status"] == "ACCEPTED"
    assert job_post(client, shop.tech, bid, "start").json()["status"] == "IN_PROGRESS"
    done = job_post(client, shop.tech, bid, "complete").json()
    assert done["status"] == "COMPLETED"
    assert [h["to_status"] for h in done["history"]] == [
        "PENDING",
        "CONFIRMED",
        "ASSIGNED",
        "ACCEPTED",
        "IN_PROGRESS",
        "COMPLETED",
    ]

    mine = client.get(f"{API}/bookings/{bid}", headers=cust).json()
    assert mine["status"] == "COMPLETED"
    assert [h["actor_role"] for h in mine["history"]] == [
        "CUSTOMER",
        "TENANT_ADMIN",
        "TENANT_ADMIN",
        "TECHNICIAN",
        "TECHNICIAN",
        "TECHNICIAN",
    ]


def test_booking_keeps_a_snapshot_of_price_and_address(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = book(client, shop, cust, addr).json()["id"]
    client.patch(
        f"{API}/tenant/services/{shop.service['id']}",
        json={"price_cents": 99900, "name": "Renamed"},
        headers=shop.admin,
    )
    assert client.delete(f"{API}/addresses/{addr}", headers=cust).status_code == 204
    again = client.get(f"{API}/bookings/{bid}", headers=cust).json()
    assert (again["price_cents"], again["service_name"]) == (49900, "Tap repair")
    assert again["address"]["line1"] == "1 MG Road"


# ----------------------------------- creating ---------------------------------------------------


def test_create_validation(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    sid = shop.service["id"]
    base = {"service_id": sid, "address_id": addr, "scheduled_at": when()}
    post = lambda body: client.post(f"{API}/bookings", json=body, headers=cust)  # noqa: E731
    assert post({**base, "scheduled_at": when(-1)}).status_code == 422  # past
    assert post({**base, "scheduled_at": "2030-01-01T10:00:00"}).status_code == 422  # no timezone
    for forbidden in (
        {"tenant_id": str(shop.tenant.id)},
        {"status": "CONFIRMED"},
        {"price_cents": 1},
        {"technician_id": shop.tech_id},
    ):
        assert post({**base, **forbidden}).status_code == 422
    assert post({**base, "service_id": "00000000-0000-0000-0000-000000000000"}).status_code == 404
    assert post({**base, "address_id": "00000000-0000-0000-0000-000000000000"}).status_code == 404
    assert post({**base, "notes": "x" * 1001}).status_code == 422


def test_cannot_book_inactive_service_or_suspended_company_or_foreign_address(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    other, other_addr = customer(client, db, "c2@example.com")
    assert book(client, shop, cust, other_addr).status_code == 404  # someone else's address
    client.patch(
        f"{API}/tenant/services/{shop.service['id']}", json={"is_active": False}, headers=shop.admin
    )
    assert book(client, shop, cust, addr).status_code == 404
    client.patch(
        f"{API}/tenant/services/{shop.service['id']}", json={"is_active": True}, headers=shop.admin
    )
    assert book(client, shop, cust, addr).status_code == 201
    shop.tenant.status = "suspended"
    db.commit()
    assert book(client, shop, cust, addr).status_code == 404


def test_only_customers_can_create_bookings(client, db):
    shop = Shop(client, db)
    _, addr = customer(client, db)
    for headers in (shop.admin, shop.tech):
        assert book(client, shop, headers, addr).status_code == 403
    assert client.post(f"{API}/bookings", json={}).status_code == 401


# ----------------------------------- state machine ----------------------------------------------


def test_invalid_jumps_are_rejected_with_409(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = book(client, shop, cust, addr).json()["id"]
    # PENDING cannot be assigned before it is confirmed
    r = admin_post(client, shop, bid, "assign", technician_id=shop.tech_id)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    assert admin_post(client, shop, bid, "unassign").status_code == 409
    assert admin_post(client, shop, bid, "confirm").status_code == 200
    assert admin_post(client, shop, bid, "confirm").status_code == 409  # twice
    assert admin_post(client, shop, bid, "assign", technician_id=shop.tech_id).status_code == 200
    # ASSIGNED: cannot start or complete without accepting
    assert job_post(client, shop.tech, bid, "start").status_code == 409
    assert job_post(client, shop.tech, bid, "complete").status_code == 409
    assert job_post(client, shop.tech, bid, "accept").status_code == 200
    assert job_post(client, shop.tech, bid, "accept").status_code == 409
    assert job_post(client, shop.tech, bid, "complete").status_code == 409  # not started
    assert admin_post(client, shop, bid, "confirm").status_code == 409


def test_customer_cannot_cancel_after_work_started_or_finished(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    job_post(client, shop.tech, bid, "accept")
    job_post(client, shop.tech, bid, "start")
    r = client.post(f"{API}/bookings/{bid}/cancel", headers=cust)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    assert admin_post(client, shop, bid, "cancel").status_code == 409  # admin neither
    job_post(client, shop.tech, bid, "complete")
    assert client.post(f"{API}/bookings/{bid}/cancel", headers=cust).status_code == 409
    assert client.get(f"{API}/bookings/{bid}", headers=cust).json()["status"] == "COMPLETED"


def test_cancel_early_records_reason_and_is_final(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    for stage in range(4):  # cancel from PENDING, CONFIRMED, ASSIGNED, ACCEPTED
        bid = book(client, shop, cust, addr).json()["id"]
        if stage >= 1:
            admin_post(client, shop, bid, "confirm")
        if stage >= 2:
            admin_post(client, shop, bid, "assign", technician_id=shop.tech_id)
        if stage >= 3:
            job_post(client, shop.tech, bid, "accept")
        r = client.post(
            f"{API}/bookings/{bid}/cancel", json={"reason": "plans changed"}, headers=cust
        )
        assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
        assert r.json()["history"][-1]["note"] == "plans changed"
        assert admin_post(client, shop, bid, "confirm").status_code == 409
        assert client.post(f"{API}/bookings/{bid}/cancel", headers=cust).status_code == 409


def test_admin_can_cancel_early_booking(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = book(client, shop, cust, addr).json()["id"]
    r = admin_post(client, shop, bid, "cancel", reason="no capacity")
    assert r.status_code == 200 and r.json()["history"][-1]["actor_role"] == "TENANT_ADMIN"


def test_technician_reject_returns_job_to_confirmed_and_it_can_be_reassigned(client, db):
    shop = Shop(client, db)
    tech2, tech2_id = shop.hire("tech2-a@example.com")
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    r = client.post(
        f"{API}/technician/jobs/{bid}/reject", json={"reason": "busy"}, headers=shop.tech
    )
    assert r.status_code == 204
    assert client.get(f"{API}/technician/jobs/{bid}", headers=shop.tech).status_code == 404
    view = client.get(f"{API}/tenant/bookings/{bid}", headers=shop.admin).json()
    assert view["status"] == "CONFIRMED" and view["technician_id"] is None
    assert view["history"][-1]["note"] == "busy"
    assert admin_post(client, shop, bid, "assign", technician_id=tech2_id).status_code == 200
    assert job_post(client, tech2, bid, "accept").status_code == 200


def test_admin_unassign(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    r = admin_post(client, shop, bid, "unassign")
    assert r.json()["status"] == "CONFIRMED" and r.json()["technician_id"] is None
    assert client.get(f"{API}/technician/jobs", headers=shop.tech).json() == []


def test_assignment_requires_an_eligible_technician(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = book(client, shop, cust, addr).json()["id"]
    admin_post(client, shop, bid, "confirm")
    _, unverified = shop.hire("unv@example.com", verified=False)
    _, no_skill = shop.hire("noskill@example.com", skill=False)
    _, away = shop.hire("away@example.com", available=False)
    for tid in (unverified, no_skill, away):
        r = admin_post(client, shop, bid, "assign", technician_id=tid)
        assert r.status_code == 409 and r.json()["error"]["code"] == "technician_not_eligible"
    assert admin_post(client, shop, bid, "assign", technician_id=shop.tech_id).status_code == 200


# ----------------------------------- who may do what --------------------------------------------


def test_technician_cannot_see_or_touch_another_technicians_job(client, db):
    shop = Shop(client, db)
    tech2, _ = shop.hire("tech2-a@example.com")
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)  # assigned to tech1
    assert client.get(f"{API}/technician/jobs", headers=tech2).json() == []
    assert client.get(f"{API}/technician/jobs/{bid}", headers=tech2).status_code == 404
    for action in ("accept", "reject", "start", "complete"):
        assert job_post(client, tech2, bid, action).status_code == 404
    assert client.get(f"{API}/bookings/{bid}", headers=cust).json()["status"] == "ASSIGNED"


def test_permissions_by_role(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    # customers and technicians cannot use admin endpoints
    for headers in (cust, shop.tech):
        assert client.get(f"{API}/tenant/bookings", headers=headers).status_code == 403
        assert admin_post.__name__  # (keeps the helper referenced)
        r = client.post(f"{API}/tenant/bookings/{bid}/confirm", headers=headers)
        assert r.status_code == 403
    # admins and customers cannot use technician endpoints
    for headers in (shop.admin, cust):
        assert client.get(f"{API}/technician/jobs", headers=headers).status_code == 403
        assert (
            client.post(f"{API}/technician/jobs/{bid}/accept", headers=headers).status_code == 403
        )
    # technicians and admins cannot use the customer endpoints
    for headers in (shop.tech, shop.admin):
        assert client.get(f"{API}/bookings", headers=headers).status_code == 403
        assert client.post(f"{API}/bookings/{bid}/cancel", headers=headers).status_code == 403
    for url in (f"{API}/bookings", f"{API}/tenant/bookings", f"{API}/technician/jobs"):
        assert client.get(url).status_code == 401


def test_customers_only_see_and_cancel_their_own_bookings(client, db):
    shop = Shop(client, db)
    c1, a1 = customer(client, db, "c1@example.com")
    c2, _ = customer(client, db, "c2@example.com")
    bid = book(client, shop, c1, a1).json()["id"]
    assert client.get(f"{API}/bookings", headers=c2).json() == []
    assert client.get(f"{API}/bookings/{bid}", headers=c2).status_code == 404
    assert client.post(f"{API}/bookings/{bid}/cancel", headers=c2).status_code == 404
    assert client.get(f"{API}/bookings/{bid}", headers=c1).json()["status"] == "PENDING"


def test_tenant_b_cannot_see_or_change_tenant_a_bookings(client, db):
    shop_a = Shop(client, db, "a")
    shop_b = Shop(client, db, "b")
    cust, addr = customer(client, db)
    bid = book(client, shop_a, cust, addr).json()["id"]
    assert client.get(f"{API}/tenant/bookings", headers=shop_b.admin).json() == []
    assert client.get(f"{API}/tenant/bookings/{bid}", headers=shop_b.admin).status_code == 404
    for action in ("confirm", "unassign", "cancel"):
        assert admin_post(client, shop_b, bid, action).status_code == 404
    assert (
        admin_post(client, shop_b, bid, "assign", technician_id=shop_b.tech_id).status_code == 404
    )
    assert (
        client.get(f"{API}/tenant/bookings/{bid}", headers=shop_a.admin).json()["status"]
        == "PENDING"
    )


def test_admin_cannot_assign_another_tenants_technician(client, db):
    shop_a = Shop(client, db, "a")
    shop_b = Shop(client, db, "b")
    cust, addr = customer(client, db)
    bid = book(client, shop_a, cust, addr).json()["id"]
    admin_post(client, shop_a, bid, "confirm")
    r = admin_post(client, shop_a, bid, "assign", technician_id=shop_b.tech_id)
    assert r.status_code == 404 and r.json()["error"]["code"] == "technician_not_found"


def test_views_do_not_leak_other_peoples_details(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    customer_view = client.get(f"{API}/bookings/{bid}", headers=cust)
    assert (
        "tech1-a@example.com" not in customer_view.text
        and "technician_id" not in customer_view.text
    )
    job = client.get(f"{API}/technician/jobs/{bid}", headers=shop.tech)
    assert job.status_code == 200 and "c1@example.com" not in job.text
    assert job.json()["address"]["line1"] == "1 MG Road" and job.json()["customer_name"]
    admin_view = client.get(f"{API}/tenant/bookings/{bid}", headers=shop.admin).json()
    assert admin_view["customer_email"] == "c1@example.com"


def test_lists_filters_and_pagination(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    ids = [book(client, shop, cust, addr).json()["id"] for _ in range(3)]
    admin_post(client, shop, ids[0], "confirm")
    assert len(client.get(f"{API}/bookings", headers=cust).json()) == 3
    assert len(client.get(f"{API}/bookings?limit=2", headers=cust).json()) == 2
    confirmed = client.get(f"{API}/bookings?status=CONFIRMED", headers=cust).json()
    assert [b["id"] for b in confirmed] == [ids[0]]
    assert len(client.get(f"{API}/tenant/bookings?status=PENDING", headers=shop.admin).json()) == 2
    assert client.get(f"{API}/bookings?status=BOGUS", headers=cust).status_code == 422
    assert client.get(f"{API}/bookings?limit=1000", headers=cust).status_code == 422


def test_cancelling_a_handed_back_booking_drops_the_old_technician_link(client, db):
    shop = Shop(client, db)
    cust, addr = customer(client, db)
    bid = ready_job(client, shop, cust, addr)
    client.post(f"{API}/technician/jobs/{bid}/reject", headers=shop.tech)
    assert client.post(f"{API}/bookings/{bid}/cancel", headers=cust).status_code == 200
    assert client.get(f"{API}/technician/jobs", headers=shop.tech).json() == []
    assert client.get(f"{API}/technician/jobs/{bid}", headers=shop.tech).status_code == 404
