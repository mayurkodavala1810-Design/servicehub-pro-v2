"""Roles and permissions, defined in one place. Routes ask for a permission, never a role name.

Frontend route guards are for usability only; the backend enforces every check.
"""

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "CUSTOMER"
    TECHNICIAN = "TECHNICIAN"
    TENANT_ADMIN = "TENANT_ADMIN"
    PLATFORM_ADMIN = "PLATFORM_ADMIN"


# Roles that can be stored on a tenant membership (customers and platform admins are global).
MEMBERSHIP_ROLES = frozenset({Role.TECHNICIAN, Role.TENANT_ADMIN})


class Permission(StrEnum):
    SERVICES_BROWSE = "services:browse"
    BOOKINGS_CREATE = "bookings:create"
    BOOKINGS_READ_OWN = "bookings:read_own"
    BOOKINGS_CANCEL_OWN = "bookings:cancel_own"
    PAYMENTS_READ_OWN = "payments:read_own"
    REVIEWS_CREATE = "reviews:create"
    JOBS_READ_ASSIGNED = "jobs:read_assigned"
    JOBS_UPDATE_ASSIGNED = "jobs:update_assigned"
    TECHNICIAN_PROFILE_OWN = "technician:profile_own"
    ADDRESSES_MANAGE_OWN = "addresses:manage_own"
    TENANT_USERS_MANAGE = "tenant:users_manage"
    TENANT_SERVICES_MANAGE = "tenant:services_manage"
    TENANT_TECHNICIANS_MANAGE = "tenant:technicians_manage"
    TENANT_BOOKINGS_MANAGE = "tenant:bookings_manage"
    TENANT_PAYMENTS_READ = "tenant:payments_read"
    TENANT_REPORTS_READ = "tenant:reports_read"
    PLATFORM_TENANTS_MANAGE = "platform:tenants_manage"
    PLATFORM_SETTINGS_MANAGE = "platform:settings_manage"


P = Permission

_BROWSE = {P.SERVICES_BROWSE}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.CUSTOMER: frozenset(
        _BROWSE
        | {
            P.BOOKINGS_CREATE,
            P.BOOKINGS_READ_OWN,
            P.BOOKINGS_CANCEL_OWN,
            P.PAYMENTS_READ_OWN,
            P.REVIEWS_CREATE,
            P.ADDRESSES_MANAGE_OWN,
        }
    ),
    Role.TECHNICIAN: frozenset(
        _BROWSE | {P.JOBS_READ_ASSIGNED, P.JOBS_UPDATE_ASSIGNED, P.TECHNICIAN_PROFILE_OWN}
    ),
    Role.TENANT_ADMIN: frozenset(
        _BROWSE
        | {
            P.TENANT_USERS_MANAGE,
            P.TENANT_SERVICES_MANAGE,
            P.TENANT_TECHNICIANS_MANAGE,
            P.TENANT_BOOKINGS_MANAGE,
            P.TENANT_PAYMENTS_READ,
            P.TENANT_REPORTS_READ,
        }
    ),
    Role.PLATFORM_ADMIN: frozenset(
        _BROWSE | {P.PLATFORM_TENANTS_MANAGE, P.PLATFORM_SETTINGS_MANAGE}
    ),
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())
