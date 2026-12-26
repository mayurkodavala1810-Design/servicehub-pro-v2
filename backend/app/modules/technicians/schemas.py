import uuid

from pydantic import BaseModel, ConfigDict, Field


class TechnicianOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    phone: str | None
    bio: str | None
    is_available: bool
    verification_status: str
    category_ids: list[uuid.UUID]


class TechnicianSelfUpdate(BaseModel):
    """What a technician may change about their own profile. Verification is NOT among them."""

    model_config = ConfigDict(extra="forbid")

    phone: str | None = Field(default=None, max_length=20, pattern=r"^[0-9+\-\s()]*$")
    bio: str | None = Field(default=None, max_length=1000)
    is_available: bool | None = None


class TechnicianAdminUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_status: str | None = Field(default=None, pattern="^(pending|verified|rejected)$")
    is_available: bool | None = None


class SkillsReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_ids: list[uuid.UUID] = Field(max_length=50)
