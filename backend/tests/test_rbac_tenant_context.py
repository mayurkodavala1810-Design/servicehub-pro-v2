import uuid

import pytest
from fastapi import Depends

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, has_permission
from app.core.security import create_access_token
from app.modules.auth.dependencies import Principal, require_permission
from tests.helpers import auth_header, login, make_membership, make_tenant, make_user


@pytest.fixture
def db(sqlite_session_factory):
    session = sqlite_session_factory()
    yield session
    session.close()


@pytest.fixture
def guarded(app):
    @app.get("/_test/manage-services")
    def manage_services(
        p: Principal = Depends(require_permission(Permission.TENANT_SERVICES_MANAGE)),
    ):
        return {"tenant_id": str(p.tenant_id)}

    @app.get("/_test/platform")
    def platform(_: Principal = Depends(require_permission(Permission.PLATFORM_TENANTS_MANAGE))):
        return {}


def test_permission_matrix():
    assert has_permission(Role.CUSTOMER, Permission.BOOKINGS_CREATE)
    assert not has_permission(Role.CUSTOMER, Permission.TENANT_SERVICES_MANAGE)
    assert has_permission(Role.TECHNICIAN, Permission.JOBS_UPDATE_ASSIGNED)
    assert not has_permission(Role.TECHNICIAN, Permission.BOOKINGS_CREATE)
    assert has_permission(Role.TENANT_ADMIN, Permission.TENANT_REPORTS_READ)
    assert not has_permission(Role.TENANT_ADMIN, Permission.PLATFORM_TENANTS_MANAGE)
    assert has_permission(Role.PLATFORM_ADMIN, Permission.PLATFORM_TENANTS_MANAGE)
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_customer_is_forbidden_from_tenant_and_platform_routes(client, guarded, db):
    make_user(db)
    tokens = login(client).json()
    assert client.get("/_test/manage-services", headers=auth_header(tokens)).status_code == 403
    assert client.get("/_test/platform", headers=auth_header(tokens)).status_code == 403


def test_no_token_on_protected_route_is_401_not_403(client, guarded):
    assert client.get("/_test/manage-services").status_code == 401


def test_tenant_admin_gets_tenant_from_membership(client, guarded, db):
    user, tenant = make_user(db), make_tenant(db)
    make_membership(db, user, tenant, "TENANT_ADMIN")
    tokens = login(client).json()
    response = client.get("/_test/manage-services", headers=auth_header(tokens))
    assert response.status_code == 200
    assert response.json()["tenant_id"] == str(tenant.id)
    assert client.get("/_test/platform", headers=auth_header(tokens)).status_code == 403


def test_technician_cannot_manage_services(client, guarded, db):
    user, tenant = make_user(db), make_tenant(db)
    make_membership(db, user, tenant, "TECHNICIAN")
    tokens = login(client).json()
    assert client.get("/_test/manage-services", headers=auth_header(tokens)).status_code == 403


def test_platform_admin_login_and_access(client, guarded, db):
    make_user(db, platform_admin=True)
    tokens = login(client).json()
    assert client.get("/_test/platform", headers=auth_header(tokens)).status_code == 200
    assert (
        client.get("/api/v1/auth/me", headers=auth_header(tokens)).json()["role"]
        == "PLATFORM_ADMIN"
    )


def test_customer_cannot_pick_a_tenant_by_sending_tenant_id(client, db):
    make_user(db)
    tenant = make_tenant(db)
    response = login(client, tenant_id=tenant.id)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_a_member"


def test_staff_cannot_log_into_another_tenant(client, db):
    user, mine, other = make_user(db), make_tenant(db, "mine"), make_tenant(db, "other")
    make_membership(db, user, mine)
    assert login(client, tenant_id=other.id).status_code == 403


def test_multiple_memberships_require_explicit_tenant(client, db):
    user, a, b = make_user(db), make_tenant(db, "a"), make_tenant(db, "b")
    make_membership(db, user, a, "TENANT_ADMIN")
    make_membership(db, user, b, "TECHNICIAN")
    needs_choice = login(client)
    assert needs_choice.status_code == 409
    assert needs_choice.json()["error"]["code"] == "tenant_selection_required"
    chosen = login(client, tenant_id=b.id).json()
    me = client.get("/api/v1/auth/me", headers=auth_header(chosen)).json()
    assert (me["role"], me["tenant_id"]) == ("TECHNICIAN", str(b.id))


def test_suspended_tenant_blocks_login_and_existing_tokens(client, db):
    user, tenant = make_user(db), make_tenant(db)
    make_membership(db, user, tenant)
    tokens = login(client).json()
    tenant.status = "suspended"
    db.commit()
    assert client.get("/api/v1/auth/me", headers=auth_header(tokens)).status_code == 401
    assert login(client, tenant_id=tenant.id).status_code == 403


def test_deactivated_membership_revokes_access_immediately(client, db):
    user, tenant = make_user(db), make_tenant(db)
    membership = make_membership(db, user, tenant)
    tokens = login(client).json()
    membership.is_active = False
    db.commit()
    assert client.get("/api/v1/auth/me", headers=auth_header(tokens)).status_code == 401
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 401


def test_token_claiming_a_role_the_user_does_not_have_is_rejected(client, db):
    user = make_user(db)  # a plain customer
    forged_admin = create_access_token(user_id=user.id, role="PLATFORM_ADMIN", tenant_id=None)
    forged_tenant = create_access_token(
        user_id=user.id, role="TENANT_ADMIN", tenant_id=uuid.uuid4()
    )
    for token in (forged_admin, forged_tenant):
        response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
