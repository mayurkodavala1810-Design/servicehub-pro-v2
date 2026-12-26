"""Service catalog rules. Tenant-side functions always filter by the caller's tenant in code, and
row-level security independently enforces the same boundary in the database."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.catalog.models import Service, ServiceCategory
from app.modules.catalog.schemas import (
    CatalogService,
    CatalogTenant,
    CategoryCreate,
    CategoryUpdate,
    ServiceCreate,
    ServiceUpdate,
)
from app.modules.tenants.models import TENANT_STATUS_ACTIVE, Tenant


def _commit_or_conflict(db: Session, code: str, message: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, code, message) from None


def get_category(db: Session, tenant_id: uuid.UUID, category_id: uuid.UUID) -> ServiceCategory:
    category = db.execute(
        select(ServiceCategory).where(
            ServiceCategory.id == category_id, ServiceCategory.tenant_id == tenant_id
        )
    ).scalar_one_or_none()
    if category is None:  # missing and "belongs to another tenant" look identical
        raise AppError(404, "category_not_found", "Category not found")
    return category


def create_category(db: Session, tenant_id: uuid.UUID, data: CategoryCreate) -> ServiceCategory:
    category = ServiceCategory(
        tenant_id=tenant_id, name=data.name.strip(), description=data.description
    )
    db.add(category)
    _commit_or_conflict(db, "category_name_taken", "A category with this name already exists")
    return category


def list_categories(
    db: Session, tenant_id: uuid.UUID, *, limit: int, offset: int
) -> list[ServiceCategory]:
    return list(
        db.execute(
            select(ServiceCategory)
            .where(ServiceCategory.tenant_id == tenant_id)
            .order_by(ServiceCategory.name, ServiceCategory.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )


def update_category(
    db: Session, tenant_id: uuid.UUID, category_id: uuid.UUID, data: CategoryUpdate
) -> ServiceCategory:
    category = get_category(db, tenant_id, category_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        category.name = changes["name"].strip()
    if "description" in changes:
        category.description = changes["description"]
    if changes.get("is_active") is not None:
        category.is_active = changes["is_active"]
    _commit_or_conflict(db, "category_name_taken", "A category with this name already exists")
    return category


def create_service(db: Session, tenant_id: uuid.UUID, data: ServiceCreate) -> Service:
    get_category(db, tenant_id, data.category_id)  # must be one of THIS tenant's categories
    service = Service(
        tenant_id=tenant_id,
        category_id=data.category_id,
        name=data.name.strip(),
        description=data.description,
        price_cents=data.price_cents,
        currency=data.currency,
        duration_minutes=data.duration_minutes,
    )
    db.add(service)
    _commit_or_conflict(db, "service_name_taken", "A service with this name already exists")
    return service


def list_services(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    category_id: uuid.UUID | None,
    is_active: bool | None,
    limit: int,
    offset: int,
) -> list[Service]:
    query = select(Service).where(Service.tenant_id == tenant_id)
    if category_id is not None:
        query = query.where(Service.category_id == category_id)
    if is_active is not None:
        query = query.where(Service.is_active.is_(is_active))
    query = query.order_by(Service.name, Service.id).limit(limit).offset(offset)
    return list(db.execute(query).scalars().all())


def update_service(
    db: Session, tenant_id: uuid.UUID, service_id: uuid.UUID, data: ServiceUpdate
) -> Service:
    service = db.execute(
        select(Service).where(Service.id == service_id, Service.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if service is None:
        raise AppError(404, "service_not_found", "Service not found")
    changes = data.model_dump(exclude_unset=True)
    if changes.get("category_id") is not None:
        get_category(db, tenant_id, changes["category_id"])
    for field in ("category_id", "price_cents", "currency", "duration_minutes", "is_active"):
        if changes.get(field) is not None:
            setattr(service, field, changes[field])
    if changes.get("name") is not None:
        service.name = changes["name"].strip()
    if "description" in changes:
        service.description = changes["description"]
    _commit_or_conflict(db, "service_name_taken", "A service with this name already exists")
    return service


# ----------------------------------- public marketplace -----------------------------------------


def _public_query():
    return (
        select(Service, ServiceCategory, Tenant)
        .join(
            ServiceCategory,
            (ServiceCategory.id == Service.category_id)
            & (ServiceCategory.tenant_id == Service.tenant_id),
        )
        .join(Tenant, Tenant.id == Service.tenant_id)
        .where(
            Service.is_active.is_(True),
            ServiceCategory.is_active.is_(True),
            Tenant.status == TENANT_STATUS_ACTIVE,
        )
    )


def _to_public(service: Service, category: ServiceCategory, tenant: Tenant) -> CatalogService:
    return CatalogService(
        id=service.id,
        name=service.name,
        description=service.description,
        price_cents=service.price_cents,
        currency=service.currency,
        duration_minutes=service.duration_minutes,
        category_name=category.name,
        tenant=CatalogTenant(id=tenant.id, name=tenant.name, slug=tenant.slug),
    )


def public_search(
    db: Session, *, q: str | None, tenant_slug: str | None, limit: int, offset: int
) -> list[CatalogService]:
    query = _public_query()
    if q:
        # autoescape: a literal "%" or "_" typed by a user must not act as a wildcard
        query = query.where(Service.name.icontains(q, autoescape=True))
    if tenant_slug:
        query = query.where(Tenant.slug == tenant_slug)
    query = query.order_by(Service.name, Service.id).limit(limit).offset(offset)
    return [_to_public(*row) for row in db.execute(query).all()]


def public_get(db: Session, service_id: uuid.UUID) -> CatalogService:
    row = db.execute(_public_query().where(Service.id == service_id)).first()
    if row is None:
        raise AppError(404, "service_not_found", "Service not found")
    return _to_public(*row)
