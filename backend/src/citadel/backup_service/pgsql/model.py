# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Optional

from pydantic import field_validator
from sqlalchemy import Column, DateTime, ForeignKey, Integer
from sqlmodel import Field

from citadel.backup_service.base import (
    BackupRecordBase,
    BackupRepositoryBase,
    BackupScheduleBase,
)


class PgSqlBackupRepository(BackupRepositoryBase, table=True):
    """Global backup repository storing PostgreSQL CNPG Barman ObjectStore backups."""

    __tablename__ = "dxc_pgsql_backup_repo"

    retention_policy: str = Field(default="30d")
    encryption: str = Field(default="")

    @field_validator("encryption")
    @classmethod
    def validate_encryption(cls, v: str) -> str:
        """Validate that encryption is one of '', 'AES256', or 'aws:kms'."""
        allowed = {"", "AES256", "aws:kms"}
        if v not in allowed:
            raise ValueError(
                "encryption must be one of: '' (none), AES256, aws:kms"
            )
        return v


class PgSqlBackupSchedule(BackupScheduleBase, table=True):
    """Scheduled backup definition mapped 1-to-1 to a CNPG ScheduledBackup CR."""

    __tablename__ = "dxc_pgsql_backup_schedule"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_pgsql_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    platform_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("dxc_pgsql_platform.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    backup_owner_reference: str = Field(default="self")

    @field_validator("backup_owner_reference")
    @classmethod
    def validate_owner_reference(cls, v: str) -> str:
        """Validate that backup_owner_reference is a supported CNPG owner reference."""
        allowed = {"none", "self", "cluster"}
        if v not in allowed:
            raise ValueError(
                f"backup_owner_reference must be one of: {', '.join(sorted(allowed))}"
            )
        return v


class PgSqlBackupRecord(BackupRecordBase, table=True):
    """DB-backed record of a CNPG Backup CR inside a PostgreSQL backup repository."""

    __tablename__ = "dxc_pgsql_backup_record"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_pgsql_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    cnpg_backup_id: Optional[str] = Field(default=None)
    begin_wal: Optional[str] = Field(default=None)
    end_wal: Optional[str] = Field(default=None)
    first_recoverability_point: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    last_recoverability_point: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
