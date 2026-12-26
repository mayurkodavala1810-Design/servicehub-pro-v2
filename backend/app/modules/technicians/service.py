"""Technician profiles. Always scoped to the caller's tenant, and confined again by RLS."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.catalog.models import ServiceCategory
from app.modules.technicians.models import Technician, TechnicianSkill
from app.modules.technicians.schemas import (
    SkillsReplace,
    TechnicianAdminUpdate,
    TechnicianOut,
    TechnicianSelfUpdate,
)
from app.modules.users.models import User


def _skills(db: Session, tenant_id: uuid.UUID, technician_ids: list[uuid.UUID]) -> dict:
    out: dict[uuid.UUID, list[uuid.UUID]] = {t: [] for t in technician_ids}
    if not technician_ids:
        return out
    rows = db.execute(
        select(TechnicianSkill.technician_id, TechnicianSkill.category_id).where(
            TechnicianSkill.tenant_id == tenant_id,
            TechnicianSkill.technician_id.in_(technician_ids),
        )
    ).all()
    for tech_id, cat_id in rows:
        out[tech_id].append(cat_id)
    for ids in out.values():
        ids.sort(key=str)
    return out


def _to_out(tech: Technician, user: User, category_ids: list[uuid.UUID]) -> TechnicianOut:
    return TechnicianOut(
        id=tech.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=tech.phone,
        bio=tech.bio,
        is_available=tech.is_available,
        verification_status=tech.verification_status,
        category_ids=category_ids,
    )


def _load(db: Session, tenant_id: uuid.UUID, *, technician_id=None, user_id=None):
    stmt = (
        select(Technician, User)
        .join(User, User.id == Technician.user_id)
        .where(Technician.tenant_id == tenant_id)
    )
    if technician_id is not None:
        stmt = stmt.where(Technician.id == technician_id)
    if user_id is not None:
        stmt = stmt.where(Technician.user_id == user_id)
    return stmt


def _one(db: Session, tenant_id: uuid.UUID, **kw) -> TechnicianOut:
    row = db.execute(_load(db, tenant_id, **kw)).first()
    if row is None:
        # Same answer for "missing" and "other tenant": no existence leak.
        raise AppError(404, "technician_not_found", "Technician not found")
    tech, user = row
    return _to_out(tech, user, _skills(db, tenant_id, [tech.id])[tech.id])


def list_technicians(
    db: Session, tenant_id: uuid.UUID, *, limit: int, offset: int
) -> list[TechnicianOut]:
    rows = db.execute(
        _load(db, tenant_id)
        .order_by(Technician.created_at, Technician.id)
        .limit(limit)
        .offset(offset)
    ).all()
    skills = _skills(db, tenant_id, [t.id for t, _ in rows])
    return [_to_out(t, u, skills[t.id]) for t, u in rows]


def get_technician(db: Session, tenant_id: uuid.UUID, technician_id: uuid.UUID) -> TechnicianOut:
    return _one(db, tenant_id, technician_id=technician_id)


def get_own(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> TechnicianOut:
    return _one(db, tenant_id, user_id=user_id)


def update_own(
    db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, data: TechnicianSelfUpdate
) -> TechnicianOut:
    tech = db.execute(
        select(Technician).where(Technician.tenant_id == tenant_id, Technician.user_id == user_id)
    ).scalar_one_or_none()
    if tech is None:
        raise AppError(404, "technician_not_found", "Technician not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "is_available" and value is None:
            continue
        setattr(tech, field, value)
    db.commit()
    return _one(db, tenant_id, user_id=user_id)


def admin_update(
    db: Session, tenant_id: uuid.UUID, technician_id: uuid.UUID, data: TechnicianAdminUpdate
) -> TechnicianOut:
    tech = db.execute(
        select(Technician).where(Technician.tenant_id == tenant_id, Technician.id == technician_id)
    ).scalar_one_or_none()
    if tech is None:
        raise AppError(404, "technician_not_found", "Technician not found")
    changes = data.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(tech, field, value)
    db.commit()
    return _one(db, tenant_id, technician_id=technician_id)


def replace_skills(
    db: Session, tenant_id: uuid.UUID, technician_id: uuid.UUID, data: SkillsReplace
) -> TechnicianOut:
    tech = db.execute(
        select(Technician).where(Technician.tenant_id == tenant_id, Technician.id == technician_id)
    ).scalar_one_or_none()
    if tech is None:
        raise AppError(404, "technician_not_found", "Technician not found")
    wanted = set(data.category_ids)
    if wanted:
        found = set(
            db.execute(
                select(ServiceCategory.id).where(
                    ServiceCategory.tenant_id == tenant_id, ServiceCategory.id.in_(wanted)
                )
            ).scalars()
        )
        if found != wanted:
            raise AppError(404, "category_not_found", "Category not found")
    db.execute(
        delete(TechnicianSkill).where(
            TechnicianSkill.tenant_id == tenant_id, TechnicianSkill.technician_id == tech.id
        )
    )
    for cat_id in wanted:
        db.add(TechnicianSkill(tenant_id=tenant_id, technician_id=tech.id, category_id=cat_id))
    db.commit()
    return _one(db, tenant_id, technician_id=technician_id)
