"""Row-level security and integrity for bookings, on REAL PostgreSQL as the restricted app role."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.rls import set_rls_context
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, get_principal
from app.modules.bookings.models import Booking, BookingStatusHistory
from tests.helpers import PASSWORD, auth_header, login
from tests.test_rls_phase5a_postgres import shop  # noqa: F401
from tests.test_rls_postgres import _create_tenant, count, pg_client, world  # noqa: F401

INSERT_BOOKING = text(
    "INSERT INTO bookings (id, tenant_id, customer_id, service_id, technician_id, status,"
    " scheduled_at, service_name, price_cents, currency, duration_minutes, address_label,"
    " address_line1, address_city, address_state, address_postal_code, address_country)"
    " VALUES (:id, :t, :c, :s, :tech, :st, :at, 'svc', 1000, 'INR', 30, 'Home', '1 Rd', 'X', 'Y',"
    " '380001', 'IN')"
)


@pytest.fixture
def bk(shop):  # noqa: F811
    """shop + bookings: A has PENDING and ASSIGNED(tech_a) for customer ucust; B has one for
    ucust (PENDING) and one for a different customer (ua) ASSIGNED to tech_b."""
    owner, app_engine, ids = shop
    rows = (
        ("a_pending", "ta", "ucust", "sa", None, "PENDING"),
        ("a_assigned", "ta", "ucust", "sa", "tech_a", "ASSIGNED"),
        ("b_pending", "tb", "ucust", "sb", None, "PENDING"),
        ("b_other_customer", "tb", "ua", "sb", "tech_b", "ASSIGNED"),
    )
    with owner.begin() as conn:
        for key, tenant, customer, service, tech, status in rows:
            ids[key] = uuid.uuid4()
            conn.execute(
                INSERT_BOOKING,
                {
                    "id": ids[key],
                    "t": ids[tenant],
                    "c": ids[customer],
                    "s": ids[service],
                    "tech": ids[tech] if tech else None,
                    "st": status,
                    "at": datetime.now(UTC) + timedelta(days=1),
                },
            )
    return owner, app_engine, ids


def ctx(engine, **kw):
    session = Session(engine)
    set_rls_context(session, **kw)
    return session


def as_customer(engine, ids, who="ucust"):
    return ctx(engine, user_id=ids[who], role="CUSTOMER")


def as_admin(engine, ids, user="ua", tenant="ta"):
    return ctx(engine, user_id=ids[user], tenant_id=ids[tenant], role="TENANT_ADMIN")


def as_tech(engine, ids, tenant="ta"):
    return ctx(engine, user_id=ids["uboth"], tenant_id=ids[tenant], role="TECHNICIAN")


# ----------------------------------- reading ----------------------------------------------------


def test_no_context_and_public_read_see_no_bookings(bk):
    _, app_engine, _ = bk
    for kwargs in ({}, {"public_read": True}):
        with ctx(app_engine, **kwargs) as s:
            assert count(s, "bookings") == 0
            assert count(s, "booking_status_history") == 0


def test_customer_sees_only_own_bookings_across_companies(bk):
    _, app_engine, ids = bk
    with as_customer(app_engine, ids) as s:
        assert count(s, "bookings") == 3  # A pending, A assigned, B pending
        assert count(s, "bookings", "customer_id <> :u", u=ids["ucust"]) == 0
    with as_customer(app_engine, ids, "ub") as s:  # another customer with no bookings
        assert count(s, "bookings") == 0


def test_tenant_admin_sees_only_own_company_bookings(bk):
    _, app_engine, ids = bk
    with as_admin(app_engine, ids) as s:
        assert count(s, "bookings") == 2
        assert count(s, "bookings", "tenant_id = :t", t=ids["tb"]) == 0
    with as_admin(app_engine, ids, "ub", "tb") as s:
        assert count(s, "bookings") == 2
        assert count(s, "bookings", "tenant_id = :t", t=ids["ta"]) == 0


def test_technician_sees_only_jobs_assigned_to_them(bk):
    _, app_engine, ids = bk
    with as_tech(app_engine, ids, "ta") as s:
        got = {r[0] for r in s.execute(text("SELECT id FROM bookings"))}
        assert got == {ids["a_assigned"]}
    with as_tech(app_engine, ids, "tb") as s:
        assert {r[0] for r in s.execute(text("SELECT id FROM bookings"))} == {
            ids["b_other_customer"]
        }


def test_platform_admin_and_role_less_contexts_cannot_read_bookings(bk):
    _, app_engine, ids = bk
    with ctx(app_engine, user_id=ids["ucust"], platform=True, role="PLATFORM_ADMIN") as s:
        assert count(s, "bookings") == 0
    with ctx(app_engine, user_id=ids["ucust"]) as s:  # verified user but no role set
        assert count(s, "bookings") == 0
    # an admin role WITHOUT a tenant sees nothing; a tenant admin's role with another tenant too
    with ctx(app_engine, user_id=ids["ua"], role="TENANT_ADMIN") as s:
        assert count(s, "bookings") == 0


# ----------------------------------- writing ----------------------------------------------------


def _new(ids, **over):
    base = {
        "id": uuid.uuid4(),
        "t": ids["ta"],
        "c": ids["ucust"],
        "s": ids["sa"],
        "tech": None,
        "st": "PENDING",
        "at": datetime.now(UTC) + timedelta(days=1),
    }
    return {**base, **over}


def test_customer_can_create_only_a_pending_unassigned_booking_for_themselves(bk):
    _, app_engine, ids = bk
    with as_customer(app_engine, ids) as s:
        s.execute(INSERT_BOOKING, _new(ids))
        s.commit()
    for bad in (
        {"st": "CONFIRMED"},
        {"st": "ASSIGNED", "tech": ids["tech_a"]},
        {"tech": ids["tech_a"]},
        {"c": ids["ub"]},  # booking on someone else's behalf
    ):
        with as_customer(app_engine, ids) as s, pytest.raises(DBAPIError, match="row-level|check"):
            s.execute(INSERT_BOOKING, _new(ids, **bad))


def test_customer_cannot_book_inactive_service_or_suspended_company(bk):
    _, app_engine, ids = bk
    with as_customer(app_engine, ids) as s:
        s.execute(text("SELECT 1"))
    owner = bk[0]
    with owner.begin() as conn:
        conn.execute(text("UPDATE services SET is_active = false WHERE id = :i"), {"i": ids["sa"]})
    with as_customer(app_engine, ids) as s, pytest.raises(DBAPIError, match="row-level"):
        s.execute(INSERT_BOOKING, _new(ids))
    with as_customer(app_engine, ids) as s, pytest.raises(DBAPIError, match="row-level"):
        s.execute(INSERT_BOOKING, _new(ids, t=ids["tc"], s=ids["sc"]))  # suspended company


def test_staff_and_platform_cannot_insert_bookings(bk):
    _, app_engine, ids = bk
    for session in (
        as_admin(app_engine, ids),
        as_tech(app_engine, ids),
        ctx(app_engine, user_id=ids["ucust"], platform=True, role="PLATFORM_ADMIN"),
    ):
        with session as s, pytest.raises(DBAPIError, match="row-level"):
            s.execute(INSERT_BOOKING, _new(ids))


def test_customer_can_only_cancel_and_only_their_own(bk):
    _, app_engine, ids = bk
    with as_customer(app_engine, ids) as s:
        cancelled = s.execute(
            text("UPDATE bookings SET status = 'CANCELLED' WHERE id = :i"),
            {"i": ids["a_pending"]},
        )
        assert cancelled.rowcount == 1
        s.commit()
    with as_customer(app_engine, ids) as s, pytest.raises(DBAPIError, match="row-level"):
        s.execute(
            text("UPDATE bookings SET status = 'CONFIRMED' WHERE id = :i"), {"i": ids["b_pending"]}
        )
    with as_customer(app_engine, ids, "ub") as s:  # someone else's booking: invisible, 0 rows
        r = s.execute(
            text("UPDATE bookings SET status = 'CANCELLED' WHERE id = :i"), {"i": ids["b_pending"]}
        )
        assert r.rowcount == 0


def test_admin_updates_only_their_own_company(bk):
    _, app_engine, ids = bk
    with as_admin(app_engine, ids, "ub", "tb") as s:
        r = s.execute(
            text("UPDATE bookings SET status = 'CONFIRMED' WHERE id = :i"), {"i": ids["a_pending"]}
        )
        assert r.rowcount == 0  # company A's booking is invisible to B's admin
    with as_admin(app_engine, ids) as s:
        r = s.execute(
            text("UPDATE bookings SET status = 'CONFIRMED' WHERE id = :i"), {"i": ids["a_pending"]}
        )
        assert r.rowcount == 1
        # moving a row to another company is refused (by the immutability trigger and by RLS)
        with pytest.raises(DBAPIError, match="row-level|immutable"):
            s.execute(
                text("UPDATE bookings SET tenant_id = :t WHERE id = :i"),
                {"t": ids["tb"], "i": ids["a_assigned"]},
            )


def test_technician_updates_only_their_own_job_and_only_forward(bk):
    _, app_engine, ids = bk
    with as_tech(app_engine, ids) as s:
        ok = s.execute(
            text("UPDATE bookings SET status = 'ACCEPTED' WHERE id = :i"), {"i": ids["a_assigned"]}
        )
        assert ok.rowcount == 1
        s.commit()
    with as_tech(app_engine, ids) as s:
        other = s.execute(
            text("UPDATE bookings SET status = 'ACCEPTED' WHERE id = :i"), {"i": ids["a_pending"]}
        )
        assert other.rowcount == 0  # not theirs, invisible
    for bad in (
        "status = 'CANCELLED'",
        "status = 'PENDING'",
        "status = 'ASSIGNED'",
        f"technician_id = '{uuid.uuid4()}'",
    ):
        with (
            as_tech(app_engine, ids) as s,
            pytest.raises(DBAPIError, match="row-level|foreign|check"),
        ):
            s.execute(text(f"UPDATE bookings SET {bad} WHERE id = :i"), {"i": ids["a_assigned"]})  # noqa: S608


def test_technician_can_hand_a_job_back_and_loses_access_when_it_moves_on(bk):
    owner, app_engine, ids = bk
    with as_tech(app_engine, ids) as s:
        r = s.execute(
            text("UPDATE bookings SET status = 'CONFIRMED' WHERE id = :i"), {"i": ids["a_assigned"]}
        )
        assert r.rowcount == 1
        s.commit()
    with as_tech(app_engine, ids) as s:
        # Still readable (PostgreSQL needs the updated row to stay visible to its updater)...
        assert count(s, "bookings") == 1
        # ...but no longer editable: a handed-back job is not theirs to act on.
        r = s.execute(
            text("UPDATE bookings SET status = 'COMPLETED' WHERE id = :i"), {"i": ids["a_assigned"]}
        )
        assert r.rowcount == 0
    with as_admin(app_engine, ids) as s:  # the admin reassigns to someone else (or un-assigns)
        s.execute(
            text("UPDATE bookings SET technician_id = NULL WHERE id = :i"), {"i": ids["a_assigned"]}
        )
        s.commit()
    with as_tech(app_engine, ids) as s:
        assert count(s, "bookings") == 0  # access ended


def test_nobody_can_delete_a_booking(bk):
    _, app_engine, ids = bk
    for session in (
        as_customer(app_engine, ids),
        as_admin(app_engine, ids),
        as_tech(app_engine, ids),
    ):
        with session as s:
            assert s.execute(text("DELETE FROM bookings")).rowcount == 0
    with as_admin(app_engine, ids) as s:
        assert count(s, "bookings") == 2


# ----------------------------------- history ----------------------------------------------------


def _history_row(ids, booking, actor, role, **over):
    return {
        "i": uuid.uuid4(),
        "t": ids["ta"],
        "b": ids[booking],
        "a": ids[actor],
        "r": role,
        **over,
    }


HISTORY_INSERT = text(
    "INSERT INTO booking_status_history (id, tenant_id, booking_id, to_status, actor_user_id,"
    " actor_role) VALUES (:i, :t, :b, 'CONFIRMED', :a, :r)"
)


def test_history_follows_booking_visibility_and_cannot_be_forged_or_rewritten(bk):
    owner, app_engine, ids = bk
    with as_admin(app_engine, ids) as s:
        s.execute(HISTORY_INSERT, _history_row(ids, "a_pending", "ua", "TENANT_ADMIN"))
        s.commit()
    with as_admin(app_engine, ids) as s:
        assert count(s, "booking_status_history") == 1
    with as_customer(app_engine, ids) as s:
        assert count(s, "booking_status_history") == 1  # customer of that booking sees it
    with as_admin(app_engine, ids, "ub", "tb") as s:
        assert count(s, "booking_status_history") == 0
    with as_tech(app_engine, ids) as s:  # a_pending is not their job
        assert count(s, "booking_status_history") == 0
    # forging another actor, a wrong role, or logging on an invisible booking all fail
    for session, row in (
        (as_admin(app_engine, ids), _history_row(ids, "a_pending", "ub", "TENANT_ADMIN")),
        (as_admin(app_engine, ids), _history_row(ids, "a_pending", "ua", "CUSTOMER")),
        (
            as_admin(app_engine, ids, "ub", "tb"),
            _history_row(ids, "a_pending", "ub", "TENANT_ADMIN"),
        ),
    ):
        with session as s, pytest.raises(DBAPIError, match="row-level"):
            s.execute(HISTORY_INSERT, row)
    # append-only: no one can update or delete
    for session in (as_admin(app_engine, ids), as_customer(app_engine, ids)):
        with session as s:
            assert s.execute(text("UPDATE booking_status_history SET note = 'x'")).rowcount == 0
            assert s.execute(text("DELETE FROM booking_status_history")).rowcount == 0
    with Session(owner) as check:
        assert count(check, "booking_status_history") == 1


# ----------------------------------- database integrity -----------------------------------------


def test_database_refuses_inconsistent_status_and_technician(bk):
    owner, _, ids = bk
    for status, tech in (("ASSIGNED", None), ("PENDING", ids["tech_a"]), ("BOGUS", None)):
        with pytest.raises(IntegrityError), owner.begin() as conn:
            conn.execute(INSERT_BOOKING, _new(ids, st=status, tech=tech))
    with pytest.raises(IntegrityError), owner.begin() as conn:  # technician of ANOTHER company
        conn.execute(INSERT_BOOKING, _new(ids, st="ASSIGNED", tech=ids["tech_b"]))
    with pytest.raises(IntegrityError), owner.begin() as conn:  # service of another company
        conn.execute(INSERT_BOOKING, _new(ids, s=ids["sb"]))


def test_booking_details_are_immutable_even_for_the_owner_connection(bk):
    owner, _, ids = bk
    for change in (
        "price_cents = 1",
        "service_name = 'x'",
        "address_line1 = 'x'",
        "scheduled_at = now()",
        f"customer_id = '{ids['ub']}'",
    ):
        with pytest.raises(DBAPIError, match="immutable"), owner.begin() as conn:
            query = f"UPDATE bookings SET {change} WHERE id = :i"  # noqa: S608 - test constants
            conn.execute(text(query), {"i": ids["a_pending"]})


def test_finished_bookings_can_never_change_again(bk):
    owner, _, ids = bk
    with owner.begin() as conn:
        conn.execute(
            text("UPDATE bookings SET status = 'CANCELLED' WHERE id = :i"), {"i": ids["a_pending"]}
        )
    with pytest.raises(DBAPIError, match="can no longer change"), owner.begin() as conn:
        conn.execute(
            text("UPDATE bookings SET status = 'CONFIRMED' WHERE id = :i"), {"i": ids["a_pending"]}
        )


# ----------------------------------- through the real HTTP stack --------------------------------


def _register(client, email):
    r = client.post(
        "/api/v1/auth/register", json={"email": email, "full_name": "C", "password": PASSWORD}
    )
    assert r.status_code == 201, r.text
    return auth_header(login(client, email).json())


def test_full_booking_life_cycle_over_http_on_postgres_and_rls_alone_protects(pg_client):  # noqa: F811
    client = pg_client

    @client.app.get("/_test/buggy-unfiltered-bookings")
    def buggy(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        return [str(b.id) for b in db.execute(select(Booking)).scalars()]

    @client.app.get("/_test/buggy-unfiltered-history")
    def buggy_history(_: Principal = Depends(get_principal), db: Session = Depends(get_db)):
        return [str(h.id) for h in db.execute(select(BookingStatusHistory)).scalars()]

    api = "/api/v1"
    root = auth_header(login(client, "root@example.com").json())
    _create_tenant(client, root, "alpha")
    _create_tenant(client, root, "beta")
    admin_a = auth_header(login(client, "boss@alpha.example").json())
    admin_b = auth_header(login(client, "boss@beta.example").json())

    def hire(admin, email):
        client.post(
            f"{api}/tenant/members",
            json={"email": email, "full_name": "T", "password": PASSWORD, "role": "TECHNICIAN"},
            headers=admin,
        )
        techs = client.get(f"{api}/tenant/technicians", headers=admin).json()
        return next(t["id"] for t in techs if t["email"] == email), auth_header(
            login(client, email).json()
        )

    cat = client.post(f"{api}/tenant/categories", json={"name": "Plumbing"}, headers=admin_a).json()
    svc = client.post(
        f"{api}/tenant/services",
        json={"category_id": cat["id"], "name": "Tap", "price_cents": 500, "duration_minutes": 30},
        headers=admin_a,
    ).json()
    tech_id, tech = hire(admin_a, "t1@alpha.example")
    _, tech_b = hire(admin_b, "t1@beta.example")
    client.patch(
        f"{api}/tenant/technicians/{tech_id}",
        json={"verification_status": "verified"},
        headers=admin_a,
    )
    client.put(
        f"{api}/tenant/technicians/{tech_id}/skills",
        json={"category_ids": [cat["id"]]},
        headers=admin_a,
    )

    c1, c2 = _register(client, "c1@example.com"), _register(client, "c2@example.com")
    address = {"label": "Home", "line1": "1 Rd", "city": "X", "state": "Y", "postal_code": "380001"}
    a1 = client.post(f"{api}/addresses", json=address, headers=c1).json()["id"]
    a2 = client.post(f"{api}/addresses", json=address, headers=c2).json()["id"]
    at = (datetime.now(UTC) + timedelta(days=2)).isoformat()

    r = client.post(
        f"{api}/bookings",
        json={"service_id": svc["id"], "address_id": a1, "scheduled_at": at},
        headers=c1,
    )
    assert r.status_code == 201, r.text
    b1 = r.json()["id"]
    b2 = client.post(
        f"{api}/bookings",
        json={"service_id": svc["id"], "address_id": a2, "scheduled_at": at},
        headers=c2,
    ).json()["id"]
    # c1 cannot book with c2's address
    assert (
        client.post(
            f"{api}/bookings",
            json={"service_id": svc["id"], "address_id": a2, "scheduled_at": at},
            headers=c1,
        ).status_code
        == 404
    )

    step = lambda url, h, **kw: client.post(f"{api}/{url}", headers=h, **kw)  # noqa: E731
    assert step(f"tenant/bookings/{b1}/confirm", admin_a).json()["status"] == "CONFIRMED"
    assert (
        step(f"tenant/bookings/{b1}/assign", admin_a, json={"technician_id": tech_id}).json()[
            "status"
        ]
        == "ASSIGNED"
    )
    # a different company's technician cannot see or accept it
    assert step(f"technician/jobs/{b1}/accept", tech_b).status_code == 404
    assert step(f"technician/jobs/{b1}/accept", tech).json()["status"] == "ACCEPTED"
    assert step(f"technician/jobs/{b1}/start", tech).json()["status"] == "IN_PROGRESS"
    assert step(f"bookings/{b1}/cancel", c1).status_code == 409  # too late to cancel
    done = step(f"technician/jobs/{b1}/complete", tech).json()
    assert [h["to_status"] for h in done["history"]] == [
        "PENDING",
        "CONFIRMED",
        "ASSIGNED",
        "ACCEPTED",
        "IN_PROGRESS",
        "COMPLETED",
    ]

    # reject path on the second booking (this is the move that hides the row from the technician)
    step(f"tenant/bookings/{b2}/confirm", admin_a)
    step(f"tenant/bookings/{b2}/assign", admin_a, json={"technician_id": tech_id})
    assert step(f"technician/jobs/{b2}/reject", tech, json={"reason": "sick"}).status_code == 204
    view = client.get(f"{api}/tenant/bookings/{b2}", headers=admin_a).json()
    assert view["status"] == "CONFIRMED" and view["history"][-1]["note"] == "sick"
    assert step(f"bookings/{b2}/cancel", c2).json()["status"] == "CANCELLED"

    # Endpoints that forgot every filter still cannot leak: RLS alone decides.
    assert client.get("/_test/buggy-unfiltered-bookings", headers=c1).json() == [b1]
    assert client.get("/_test/buggy-unfiltered-bookings", headers=c2).json() == [b2]
    assert sorted(client.get("/_test/buggy-unfiltered-bookings", headers=admin_a).json()) == sorted(
        [b1, b2]
    )
    assert client.get("/_test/buggy-unfiltered-bookings", headers=admin_b).json() == []
    assert client.get("/_test/buggy-unfiltered-bookings", headers=tech_b).json() == []
    assert client.get("/_test/buggy-unfiltered-bookings", headers=root).json() == []
    assert client.get("/_test/buggy-unfiltered-bookings", headers=tech).json() == [b1]
    assert [j["id"] for j in client.get(f"{api}/technician/jobs", headers=tech).json()] == [b1]
    assert len(client.get("/_test/buggy-unfiltered-history", headers=c1).json()) == 6
    assert client.get("/_test/buggy-unfiltered-history", headers=admin_b).json() == []
