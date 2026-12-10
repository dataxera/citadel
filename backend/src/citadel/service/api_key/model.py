# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field as PydanticField, field_validator

from citadel.fw.auth.api_key import UserApiKey


class ApiKeyCreateRequest(BaseModel):
    """Request schema for creating a new user API key."""

    name: str = PydanticField(min_length=1, max_length=64)
    read_only: bool = False
    expires_at: Optional[datetime] = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        """Trim whitespace and ensure name is non-empty."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("API key name cannot be empty")
        return cleaned


class ApiKeyUpdateRequest(BaseModel):
    """Request schema for updating an existing user API key."""

    name: Optional[str] = PydanticField(default=None, min_length=1, max_length=64)
    read_only: Optional[bool] = None
    is_active: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def strip_optional_name(cls, v: Optional[str]) -> Optional[str]:
        """Trim whitespace when name is provided."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("API key name cannot be empty")
        return cleaned


class ApiKeyResponse(BaseModel):
    """Public API key metadata schema (never exposes raw secret or hash)."""

    id: int
    uuid: UUID
    user_id: int
    name: str
    key_prefix: str
    read_only: bool
    is_active: bool
    expires_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    created: datetime
    modified: datetime


class ApiKeyCreateResponse(ApiKeyResponse):
    """Response schema returned once on creation, including the plaintext API key."""

    api_key: str


__all__ = [
    "UserApiKey",
    "ApiKeyCreateRequest",
    "ApiKeyUpdateRequest",
    "ApiKeyResponse",
    "ApiKeyCreateResponse",
]
