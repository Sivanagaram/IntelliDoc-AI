from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import EmailStr, Field

from app.contracts.enums import Role
from app.core.schemas import Schema


class RegisterIn(Schema):
    org_name: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


class LoginIn(Schema):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RefreshIn(Schema):
    refresh_token: str = Field(min_length=1)


class AcceptInvitationIn(Schema):
    token: str = Field(min_length=1)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=256)


class TokenPair(Schema):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class OrgRef(Schema):
    id: UUID
    name: str
    slug: str


class UserMe(Schema):
    id: UUID
    email: str
    full_name: str
    role: Role
    org: OrgRef
