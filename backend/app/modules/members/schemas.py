import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class MemberCreate(BaseModel):
    """No tenant_id field on purpose: the tenant always comes from the caller's verified token."""

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=10, max_length=128)
    role: Literal["TECHNICIAN", "TENANT_ADMIN"]

    @field_validator("full_name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class MemberUpdate(BaseModel):
    is_active: bool


class MemberOut(BaseModel):
    id: uuid.UUID  # membership id
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
