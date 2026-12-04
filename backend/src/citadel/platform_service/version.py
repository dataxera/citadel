# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

import pydantic
from sqlalchemy import UniqueConstraint
from sqlalchemy_utils import JSONType, UUIDType
from sqlmodel import Field

from citadel.fw.model import Base


class PlatformVersion(Base, table=True):
    """Immutable configuration snapshot for a platform service instance."""

    __tablename__ = "platform_version"
    __table_args__ = (
        UniqueConstraint(
            "service_type",
            "platform_id",
            "version",
            name="uq_platform_version_instance",
        ),
    )

    project_id: int = Field(index=True)
    service_type: str = Field(index=True, max_length=64)
    platform_id: int = Field(index=True)
    platform_uuid: UUID = Field(sa_type=UUIDType(), index=True)
    version: int = Field(index=True)
    action: str = Field(default="update", max_length=32)
    snapshot: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
    changed_fields: list[str] = Field(default_factory=list, sa_type=JSONType())
    change_summary: Optional[str] = Field(default=None, max_length=500)
    created_by: Optional[str] = Field(default=None, max_length=255)


class PlatformRollbackRequest(pydantic.BaseModel):
    """Request payload for rolling back a platform service to a previous version."""

    version: int = pydantic.Field(ge=1)


class PlatformVersionRead(pydantic.BaseModel):
    """API representation of a platform service version with redacted secrets."""

    id: int
    version: int
    action: str
    change_summary: Optional[str] = None
    changed_fields: list[str] = pydantic.Field(default_factory=list)
    created_by: Optional[str] = None
    created: datetime
    is_current: bool = False
    snapshot: dict[str, Any] = pydantic.Field(default_factory=dict)
    diff_from_current: Optional[dict[str, dict[str, Any]]] = None
