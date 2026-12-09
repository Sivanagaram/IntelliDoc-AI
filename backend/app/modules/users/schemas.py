from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, EmailStr, Field

from app.contracts.enums import Role
from app.core.schemas import Schema


class OrgSettings(Schema):
    """Known keys are validated; extra keys (e.g. `today`, `risk_weights`, `allowed_jurisdictions`) pass through
    to the ML risk engine via RiskContext.org_settings."""
    model_config = ConfigDict(from_attributes=True, extra="allow")

    llm_provider: Literal["gemini", "openai"] = "gemini"
    redact_pii: bool = True
    review_threshold: float = Field(0.7, ge=0, le=1)
    retention_days: int = Field(30, ge=1, le=3650)


class OrgSettingsPatch(Schema):
    model_config = ConfigDict(extra="allow")

    llm_provider: Literal["gemini", "openai"] | None = None
    redact_pii: bool | None = None
    review_threshold: float | None = Field(None, ge=0, le=1)
    retention_days: int | None = Field(None, ge=1, le=3650)


class Organization(Schema):
    id: UUID
    name: str
    slug: str
    settings: OrgSettings
    created_at: datetime
    updated_at: datetime


class OrganizationPatch(Schema):
    name: str | None = Field(None, min_length=1, max_length=200)
    settings: OrgSettingsPatch | None = None


class UserOut(Schema):
    id: UUID
    email: str
    full_name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserPatch(Schema):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(None, min_length=1, max_length=200)


class InvitationCreate(Schema):
    email: EmailStr
    role: Role


class InvitationOut(Schema):
    id: UUID
    email: str
    role: Role
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime
    token: str | None = None          # returned once at creation (no email delivery in v1)
    accept_url: str | None = None
