# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Literal, Optional
from datetime import datetime

from croniter import croniter
from pydantic import field_validator
from sqlalchemy import DateTime, String, Text
from sqlalchemy_utils import JSONType
from sqlmodel import Field

from citadel.fw.model import Base, NamedBase


def parse_s3_uri(uri: str) -> tuple[str, str]:
    """Parse an s3://bucket/prefix URI into a (bucket, prefix) tuple."""
    cleaned = (uri or "").strip()
    if not cleaned.startswith("s3://"):
        raise ValueError("Backup destination must be a valid S3 URI (starts with s3://)")
    remainder = cleaned.removeprefix("s3://")
    parts = remainder.split("/", 1)
    bucket = parts[0].strip()
    if not bucket:
        raise ValueError("Backup destination must include a bucket name")
    prefix = parts[1].strip("/") if len(parts) > 1 else ""
    if ".." in prefix.split("/"):
        raise ValueError("Backup destination prefix must not contain '..' segments")
    return bucket, prefix


def validate_cron_expression(value: str) -> str:
    """Validate that a string is a valid 5-field cron expression."""
    cleaned = (value or "").strip()
    if len(cleaned.split()) != 5 or not croniter.is_valid(cleaned):
        raise ValueError(
            "Schedule must be a valid 5-field cron expression (e.g. '0 2 * * *')"
        )
    return cleaned


class BackupRepositoryBase(NamedBase):
    """Base SQLModel class for global backup repositories."""

    description: Optional[str] = Field(default=None, sa_type=Text)
    s3_storage_id: int = Field(foreign_key="dxc_s3_storage.id", index=True)
    backup_destination: str = Field()

    @field_validator("backup_destination", mode="before")
    @classmethod
    def validate_backup_destination(cls, v: Any) -> str:
        """Validate that backup_destination is a valid s3:// URI with a bucket name."""
        if v is None:
            raise ValueError("Backup destination is required")
        cleaned = str(v).strip()
        parse_s3_uri(cleaned)
        return cleaned.rstrip("/")


class BackupScheduleBase(Base):
    """Base SQLModel class for backup schedules belonging to a repository."""

    name: str = Field(index=True)
    enabled: bool = Field(default=True)
    schedule: str = Field(default="0 2 * * *")
    last_run_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    last_status: Optional[str] = Field(default=None)

    @field_validator("schedule", mode="before")
    @classmethod
    def validate_schedule(cls, v: Any) -> str:
        """Validate that schedule is a valid 5-field cron expression."""
        return validate_cron_expression(str(v) if v is not None else "")


class BackupRecordBase(Base):
    """Base SQLModel class for DB-backed backup records inside a repository."""

    backup_identifier: str = Field(index=True)
    source_platform_id: Optional[int] = Field(default=None, index=True)
    source_cluster_name: str = Field(index=True)
    source_project_name: Optional[str] = Field(default=None)
    trigger_type: Literal["manual", "scheduled", "discovered"] = Field(
        default="manual", sa_type=String()
    )
    status: Literal["pending", "running", "completed", "failed", "deleted"] = Field(
        default="pending", index=True, sa_type=String()
    )
    started_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    completed_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    error_message: Optional[str] = Field(default=None, sa_type=Text)
    metadata_json: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())


class BackupServiceBase:
    """Shared widget and helper mixin for backup repository services."""

    @classmethod
    def base_widgets(cls) -> dict[str, Any]:
        """Return common form widget metadata for backup repository models."""
        return {
            "name": {"order": 1},
            "title": {"order": 2},
            "description": {"order": 3, "column_span": 2},
            "s3_storage_id": {
                "order": 10,
                "label": "S3 Storage",
                "fieldset": "storage",
            },
            "backup_destination": {
                "order": 11,
                "label": "Backup S3 Location",
                "type": "s3-location",
                "scheme": "s3",
                "path_label": "Backup Path",
                "path_placeholder": "e.g. backups",
                "fieldset": "storage",
                "column_span": 2,
                "storage_field": "s3_storage_id",
                "merged_fields": ["s3_storage_id"],
            },
        }
