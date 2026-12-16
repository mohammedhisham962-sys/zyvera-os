"""Authentication and identity Pydantic schemas."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import normalize_email


SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def slugify_name(name: str) -> str:
    """Derive a clean lowercase URL slug from an organization name."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return cleaned or "org"


class RegisterRequest(BaseModel):
    """Public client organization registration payload (strictly forbids role injection)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=10, max_length=72)
    organization_name: str = Field(..., min_length=2, max_length=255)
    organization_slug: str | None = Field(default=None, min_length=2, max_length=120)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_input_email(cls, value: str) -> str:
        if isinstance(value, str):
            return normalize_email(value)
        return value

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes.")
        return value

    @field_validator("full_name", "organization_name")
    @classmethod
    def strip_text(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Field must contain at least 2 non-whitespace characters.")
        return stripped

    @field_validator("organization_slug", mode="before")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not SLUG_PATTERN.match(cleaned):
            raise ValueError("Slug must use lowercase letters, digits, and single hyphens.")
        return cleaned


class LoginRequest(BaseModel):
    """User login payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_input_email(cls, value: str) -> str:
        if isinstance(value, str):
            return normalize_email(value)
        return value


class UserOut(BaseModel):
    """Public user representation (strictly excludes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    platform_role: str | None = None
    is_active: bool
    is_verified: bool
    created_at: datetime


class OrganizationOut(BaseModel):
    """Organization summary response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    status: str
    created_at: datetime


class MembershipOut(BaseModel):
    """Organization membership response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    created_at: datetime


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut
    organization: OrganizationOut | None = None
    memberships: list[MembershipOut] = Field(default_factory=list)


class MeResponse(BaseModel):
    """Current authenticated user profile and memberships."""

    user: UserOut
    memberships: list[MembershipOut]


class LogoutResponse(BaseModel):
    """Logout confirmation response."""

    message: str


class AcceptInviteRequest(BaseModel):
    """Complete account setup from a single-use organization invitation."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    full_name: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=10, max_length=72)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Full name must contain at least 2 characters.")
        return stripped

    @field_validator("password")
    @classmethod
    def validate_invite_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes.")
        return value
