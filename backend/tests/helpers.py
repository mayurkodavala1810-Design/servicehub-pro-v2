import uuid

from app.core.security import hash_password
from app.modules.tenants.models import Tenant, TenantMembership
from app.modules.users.models import User

PASSWORD = "correct-horse-battery"


def make_user(db, email="u@example.com", *, active=True, platform_admin=False) -> User:
    user = User(
        email=email,
        password_hash=hash_password(PASSWORD),
        full_name="Test User",
        is_active=active,
        is_platform_admin=platform_admin,
    )
    db.add(user)
    db.commit()
    return user


def make_tenant(db, slug="acme", status="active") -> Tenant:
    tenant = Tenant(name=slug.title(), slug=slug, status=status)
    db.add(tenant)
    db.commit()
    return tenant


def make_membership(db, user, tenant, role="TENANT_ADMIN", active=True) -> TenantMembership:
    membership = TenantMembership(user_id=user.id, tenant_id=tenant.id, role=role, is_active=active)
    db.add(membership)
    db.commit()
    return membership


def login(client, email="u@example.com", password=PASSWORD, tenant_id: uuid.UUID | None = None):
    body = {"email": email, "password": password}
    if tenant_id is not None:
        body["tenant_id"] = str(tenant_id)
    return client.post("/api/v1/auth/login", json=body)


def auth_header(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}
