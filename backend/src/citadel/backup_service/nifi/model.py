# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import timedelta
import re
from typing import Any, Optional

from pydantic import field_validator
from sqlalchemy import Column, ForeignKey, Integer
from sqlalchemy_utils import JSONType
from sqlmodel import Field

from citadel.backup_service.base import (
    BackupRecordBase,
    BackupRepositoryBase,
    BackupScheduleBase,
)

RETENTION_DURATION_RE = re.compile(r"^([1-9][0-9]*)([hdw])$")
NIFI_PG_ID_RE = re.compile(
    r"^(root|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)


def validate_retention_policy(raw: Any, *, allow_none: bool = False) -> Optional[str]:
    """Validate a time-based retention duration string such as '24h', '7d', '30d', or '4w'."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if allow_none:
            return None
        raise ValueError("retention_policy is required (e.g. '7d', '30d', '24h')")
    cleaned = str(raw).strip().lower()
    if not RETENTION_DURATION_RE.match(cleaned):
        raise ValueError(
            f"Invalid retention_policy '{raw}': must be a positive duration using h, d, or w (e.g. '24h', '7d', '30d', '4w')"
        )
    return cleaned


def retention_to_timedelta(policy: str) -> timedelta:
    """Convert a validated retention duration string into a timedelta."""
    cleaned = validate_retention_policy(policy)
    assert cleaned is not None
    match = RETENTION_DURATION_RE.match(cleaned)
    assert match is not None
    amount = int(match.group(1))
    unit = match.group(2)
    if unit == "h":
        return timedelta(hours=amount)
    if unit == "d":
        return timedelta(days=amount)
    if unit == "w":
        return timedelta(weeks=amount)
    raise ValueError(f"Unsupported retention unit '{unit}'")


def validate_process_group_ids(raw: Any) -> list[str]:
    """Validate an optional list of NiFi process group IDs (UUIDs or 'root')."""
    if raw is None or raw == "" or raw == []:
        return []
    if not isinstance(raw, list):
        raise ValueError("process_group_ids must be a list of process group IDs")
    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw:
        pg_id = str(item or "").strip()
        if not pg_id:
            continue
        if not NIFI_PG_ID_RE.match(pg_id):
            raise ValueError(
                f"Invalid NiFi process group ID '{pg_id}': expected 'root' or a UUID"
            )
        norm = pg_id.lower()
        if norm not in seen:
            seen.add(norm)
            deduped.append(norm)
    return deduped


class NifiBackupRepository(BackupRepositoryBase, table=True):
    """Global backup repository storing Apache NiFi flow snapshot backups in S3."""

    __tablename__ = "dxc_nifi_backup_repo"

    retention_policy: str = Field(default="30d")

    @field_validator("retention_policy", mode="before")
    @classmethod
    def _validate_retention(cls, v: Any) -> str:
        """Validate repository default time-based retention policy."""
        result = validate_retention_policy(v, allow_none=False)
        assert result is not None
        return result


class NifiBackupSchedule(BackupScheduleBase, table=True):
    """Scheduled NiFi flow snapshot backup mapped 1-to-1 to a Kubernetes CronJob."""

    __tablename__ = "dxc_nifi_backup_schedule"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_nifi_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    platform_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("dxc_nifi_platform.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    process_group_ids: list[str] = Field(default_factory=list, sa_type=JSONType())
    include_referenced_services: bool = Field(default=True)
    retention_policy: Optional[str] = Field(default=None)

    @field_validator("process_group_ids", mode="before")
    @classmethod
    def _validate_pg_ids(cls, v: Any) -> list[str]:
        """Validate optional list of NiFi process group IDs."""
        return validate_process_group_ids(v)

    @field_validator("retention_policy", mode="before")
    @classmethod
    def _validate_retention(cls, v: Any) -> Optional[str]:
        """Validate optional per-schedule retention policy override."""
        return validate_retention_policy(v, allow_none=True)


class NifiBackupRecord(BackupRecordBase, table=True):
    """DB-backed record of an Apache NiFi flow snapshot backup stored in S3."""

    __tablename__ = "dxc_nifi_backup_record"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_nifi_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    job_name: Optional[str] = Field(default=None)
    include_referenced_services: bool = Field(default=True)
    process_groups: list[dict[str, Any]] = Field(
        default_factory=list, sa_type=JSONType()
    )
    s3_prefix: Optional[str] = Field(default=None)
    nifi_version: Optional[str] = Field(default=None)
    sensitive_props_warning: bool = Field(default=True)
