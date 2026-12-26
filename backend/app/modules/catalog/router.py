import uuid
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.db.rls import set_rls_context
from app.db.session import get_db
from app.modules.auth.dependencies import Principal, require_permission
from app.modules.catalog import service
from app.modules.catalog.schemas import (
    CatalogService,
    CategoryCreate,
    CategoryOut,
    CategoryUpdate,
    ServiceCreate,
    ServiceOut,
    ServiceUpdate,
)

TenantAdmin = Depends(require_permission(Permission.TENANT_SERVICES_MANAGE))
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]

tenant_router = APIRouter(prefix="/tenant", tags=["catalog (tenant admin)"])
public_router = APIRouter(prefix="/catalog", tags=["catalog (public)"])


def _tenant_id(principal: Principal) -> uuid.UUID:
    if principal.tenant_id is None:  # cannot happen for TENANT_ADMIN; fail closed regardless
        raise PermissionError("no tenant context")
    return principal.tenant_id


# ----------------------------------- tenant admin -----------------------------------------------


@tenant_router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    data: CategoryCreate, principal: Principal = TenantAdmin, db: Session = Depends(get_db)
) -> CategoryOut:
    return CategoryOut.model_validate(service.create_category(db, _tenant_id(principal), data))


@tenant_router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    limit: Limit = 50,
    offset: Offset = 0,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> list[CategoryOut]:
    rows = service.list_categories(db, _tenant_id(principal), limit=limit, offset=offset)
    return [CategoryOut.model_validate(r) for r in rows]


@tenant_router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: uuid.UUID,
    data: CategoryUpdate,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> CategoryOut:
    row = service.update_category(db, _tenant_id(principal), category_id, data)
    return CategoryOut.model_validate(row)


@tenant_router.post("/services", response_model=ServiceOut, status_code=201)
def create_service(
    data: ServiceCreate, principal: Principal = TenantAdmin, db: Session = Depends(get_db)
) -> ServiceOut:
    return ServiceOut.model_validate(service.create_service(db, _tenant_id(principal), data))


@tenant_router.get("/services", response_model=list[ServiceOut])
def list_services(
    category_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> list[ServiceOut]:
    rows = service.list_services(
        db,
        _tenant_id(principal),
        category_id=category_id,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    return [ServiceOut.model_validate(r) for r in rows]


@tenant_router.patch("/services/{service_id}", response_model=ServiceOut)
def update_service(
    service_id: uuid.UUID,
    data: ServiceUpdate,
    principal: Principal = TenantAdmin,
    db: Session = Depends(get_db),
) -> ServiceOut:
    return ServiceOut.model_validate(
        service.update_service(db, _tenant_id(principal), service_id, data)
    )


# ----------------------------------- public marketplace -----------------------------------------


def public_db(db: Session = Depends(get_db)) -> Iterator[Session]:
    """Anonymous read access to ACTIVE listings only; the database policies enforce the limit."""
    set_rls_context(db, public_read=True)
    yield db


@public_router.get("/services", response_model=list[CatalogService])
def search_services(
    q: Annotated[str | None, Query(max_length=100)] = None,
    tenant: Annotated[str | None, Query(max_length=63)] = None,
    limit: Limit = 20,
    offset: Offset = 0,
    db: Session = Depends(public_db),
) -> list[CatalogService]:
    return service.public_search(db, q=q, tenant_slug=tenant, limit=limit, offset=offset)


@public_router.get("/services/{service_id}", response_model=CatalogService)
def get_service(service_id: uuid.UUID, db: Session = Depends(public_db)) -> CatalogService:
    return service.public_get(db, service_id)
