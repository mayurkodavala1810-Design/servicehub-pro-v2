import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_PRICE_CENTS = 100_000_000  # 1,000,000.00 in minor units; a sanity cap, not a business rule


def _strip_required(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)

    _strip = field_validator("name")(_strip_required)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool


class ServiceCreate(BaseModel):
    category_id: uuid.UUID
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price_cents: int = Field(ge=0, le=MAX_PRICE_CENTS)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    duration_minutes: int = Field(ge=1, le=1440)

    _strip = field_validator("name")(_strip_required)


class ServiceUpdate(BaseModel):
    category_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price_cents: int | None = Field(default=None, ge=0, le=MAX_PRICE_CENTS)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    is_active: bool | None = None


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category_id: uuid.UUID
    name: str
    description: str | None
    price_cents: int
    currency: str
    duration_minutes: int
    is_active: bool


class CatalogTenant(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class CatalogService(BaseModel):
    """What the public marketplace shows: no internal flags, no unpublished data."""

    id: uuid.UUID
    name: str
    description: str | None
    price_cents: int
    currency: str
    duration_minutes: int
    category_name: str
    tenant: CatalogTenant
