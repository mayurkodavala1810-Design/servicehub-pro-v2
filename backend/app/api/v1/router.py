"""Versioned API root. Module routers are included here as they are built."""

from fastapi import APIRouter

from app.modules.addresses.router import router as addresses_router
from app.modules.auth.router import router as auth_router
from app.modules.bookings.router import admin_router as bookings_admin_router
from app.modules.bookings.router import customer_router as bookings_customer_router
from app.modules.bookings.router import technician_router as jobs_router
from app.modules.catalog.router import public_router as catalog_public_router
from app.modules.catalog.router import tenant_router as catalog_tenant_router
from app.modules.members.router import router as members_router
from app.modules.technicians.router import admin_router as technicians_admin_router
from app.modules.technicians.router import self_router as technicians_self_router
from app.modules.tenants.router import router as tenants_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(tenants_router)
api_v1_router.include_router(members_router)
api_v1_router.include_router(catalog_tenant_router)
api_v1_router.include_router(catalog_public_router)
api_v1_router.include_router(technicians_admin_router)
api_v1_router.include_router(technicians_self_router)
api_v1_router.include_router(addresses_router)
api_v1_router.include_router(bookings_customer_router)
api_v1_router.include_router(bookings_admin_router)
api_v1_router.include_router(jobs_router)
