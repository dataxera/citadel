# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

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

DORIS_SYSTEM_DATABASES: frozenset[str] = frozenset(
    {"information_schema", "__internal_schema", "mysql"}
)
DORIS_DB_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


def validate_database_list(raw: Any) -> Optional[str]:
    """Validate an optional comma-separated Doris database allowlist."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    deduped: list[str] = []
    seen: set[str] = set()
    for part in text.split(","):
        db_name = part.strip()
        if not db_name:
            raise ValueError(
                "databases must not contain empty entries between commas"
            )
        if not DORIS_DB_IDENTIFIER_RE.match(db_name):
            raise ValueError(
                f"Invalid Doris database name '{db_name}': must match ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
            )
        lowered = db_name.lower()
        if lowered in DORIS_SYSTEM_DATABASES:
            raise ValueError(
                f"System database '{db_name}' cannot be included in backups"
            )
        if lowered not in seen:
            seen.add(lowered)
            deduped.append(db_name)
    return ",".join(deduped) if deduped else None


class DorisBackupRepository(BackupRepositoryBase, table=True):
    """Global backup repository storing Apache Doris native SQL snapshot backups."""

    __tablename__ = "dxc_doris_backup_repo"

    default_retention_count: int = Field(default=7)

    @field_validator("default_retention_count", mode="before")
    @classmethod
    def validate_retention_count(cls, v: Any) -> int:
        """Validate that default_retention_count is between 1 and 365."""
        if v is None:
            return 7
        val = int(v)
        if val < 1 or val > 365:
            raise ValueError("default_retention_count must be between 1 and 365")
        return val


class DorisBackupSchedule(BackupScheduleBase, table=True):
    """Scheduled backup definition mapped 1-to-1 to a Kubernetes CronJob."""

    __tablename__ = "dxc_doris_backup_schedule"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    platform_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("dxc_doris_platform.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    databases: Optional[str] = Field(default=None)
    retention_count: int = Field(default=7)

    @field_validator("databases", mode="before")
    @classmethod
    def validate_databases(cls, v: Any) -> Optional[str]:
        """Validate optional comma-separated Doris database allowlist."""
        return validate_database_list(v)

    @field_validator("retention_count", mode="before")
    @classmethod
    def validate_retention_count(cls, v: Any) -> int:
        """Validate that retention_count is between 1 and 365."""
        if v is None:
            return 7
        val = int(v)
        if val < 1 or val > 365:
            raise ValueError("retention_count must be between 1 and 365")
        return val


class DorisBackupRecord(BackupRecordBase, table=True):
    """DB-backed record of an Apache Doris backup snapshot inside a repository."""

    __tablename__ = "dxc_doris_backup_record"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    repo_name: Optional[str] = Field(default=None)
    job_name: Optional[str] = Field(default=None)
    databases: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSONType())
