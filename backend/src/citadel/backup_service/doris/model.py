# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from typing import Any, Literal, Optional

from pydantic import field_validator
from sqlalchemy import Column, ForeignKey, Integer, String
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

DDL_OBJECT_KEYS: tuple[str, ...] = (
    "databases",
    "tables",
    "views",
    "materialized_views",
    "catalogs",
    "roles",
    "users",
    "grants",
)

DDL_PRESET_DEFAULTS: dict[str, dict[str, bool]] = {
    "full_metadata": {k: True for k in DDL_OBJECT_KEYS},
    "schema_only": {
        "databases": True,
        "tables": True,
        "views": True,
        "materialized_views": True,
        "catalogs": False,
        "roles": False,
        "users": False,
        "grants": False,
    },
}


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


def validate_table_scope(raw: Any) -> dict[str, Any]:
    """Validate optional table/partition include or exclude scope JSON."""
    if raw is None or raw == {}:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("table_scope must be an object")

    mode = str(raw.get("mode") or "all").strip().lower()
    if mode not in ("all", "include", "exclude"):
        raise ValueError(
            f"Invalid table_scope mode '{mode}': must be 'all', 'include', or 'exclude'"
        )
    if mode == "all":
        return {"mode": "all", "entries": []}

    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, list) or len(raw_entries) == 0:
        raise ValueError(
            f"table_scope entries must be a non-empty list when mode is '{mode}'"
        )

    cleaned_entries: list[dict[str, Any]] = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            raise ValueError("Each table_scope entry must be an object")
        db_name = str(entry.get("database") or "").strip()
        if not DORIS_DB_IDENTIFIER_RE.match(db_name):
            raise ValueError(
                f"Invalid Doris database name '{db_name}': must match ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
            )
        if db_name.lower() in DORIS_SYSTEM_DATABASES:
            raise ValueError(
                f"System database '{db_name}' cannot be included in table_scope"
            )

        table_name = str(entry.get("table") or "").strip()
        if table_name and not DORIS_DB_IDENTIFIER_RE.match(table_name):
            raise ValueError(
                f"Invalid Doris table name '{table_name}': must match ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
            )

        raw_parts = entry.get("partitions") or []
        if not isinstance(raw_parts, list):
            raise ValueError("table_scope entry partitions must be a list")
        deduped_parts: list[str] = []
        seen_parts: set[str] = set()
        for p in raw_parts:
            p_name = str(p).strip()
            if not p_name:
                continue
            if not DORIS_DB_IDENTIFIER_RE.match(p_name):
                raise ValueError(
                    f"Invalid Doris partition name '{p_name}': must match ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
                )
            if p_name not in seen_parts:
                seen_parts.add(p_name)
                deduped_parts.append(p_name)

        if deduped_parts and not table_name:
            raise ValueError(
                "table_scope entry must specify a table name when partitions are listed"
            )

        item: dict[str, Any] = {
            "database": db_name,
            "table": table_name or None,
            "partitions": deduped_parts,
        }
        cleaned_entries.append(item)

    return {"mode": mode, "entries": cleaned_entries}


def validate_ddl_objects(
    raw: Any, preset: str = "full_metadata"
) -> dict[str, bool]:
    """Validate and normalize DDL & Metadata include_objects flags for a preset."""
    preset_key = (preset or "full_metadata").strip().lower()
    if preset_key in DDL_PRESET_DEFAULTS:
        if raw is None or raw == {}:
            return dict(DDL_PRESET_DEFAULTS[preset_key])
    if raw is None or raw == {}:
        return dict(DDL_PRESET_DEFAULTS["full_metadata"])
    if not isinstance(raw, dict):
        raise ValueError("include_objects must be an object")
    return {k: bool(raw.get(k, False)) for k in DDL_OBJECT_KEYS}


RETENTION_DURATION_RE = re.compile(r"^([1-9][0-9]*)([hdw])$")


def validate_retention_policy(raw: Any, *, default: str = "30d") -> str:
    """Validate a duration-based retention policy such as '24h', '7d', '30d', or '4w'."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    cleaned = str(raw).strip().lower()
    if not RETENTION_DURATION_RE.match(cleaned):
        raise ValueError(
            f"Invalid retention_policy '{raw}': must be a positive duration using h, d, or w (e.g. '24h', '7d', '30d', '4w')"
        )
    return cleaned


class DorisBackupRepository(BackupRepositoryBase, table=True):
    """Global backup repository storing Apache Doris native SQL snapshots, DDL dumps, and exports."""

    __tablename__ = "dxc_doris_backup_repo"

    retention_policy: str = Field(default="30d")

    @field_validator("retention_policy", mode="before")
    @classmethod
    def validate_retention(cls, v: Any) -> str:
        """Validate that retention_policy is a valid duration string (e.g. '7d', '30d')."""
        return validate_retention_policy(v, default="30d")


class DorisBackupSchedule(BackupScheduleBase, table=True):
    """Scheduled snapshot backup definition mapped 1-to-1 to a Kubernetes CronJob."""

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
    table_scope: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
    retention_policy: str = Field(default="30d")

    @field_validator("databases", mode="before")
    @classmethod
    def validate_databases(cls, v: Any) -> Optional[str]:
        """Validate optional comma-separated Doris database allowlist."""
        return validate_database_list(v)

    @field_validator("table_scope", mode="before")
    @classmethod
    def validate_scope(cls, v: Any) -> dict[str, Any]:
        """Validate optional table/partition include or exclude scope."""
        return validate_table_scope(v)

    @field_validator("retention_policy", mode="before")
    @classmethod
    def validate_retention(cls, v: Any) -> str:
        """Validate that retention_policy is a valid duration string (e.g. '7d', '30d')."""
        return validate_retention_policy(v, default="30d")


class DorisBackupRecord(BackupRecordBase, table=True):
    """DB-backed record of an Apache Doris snapshot backup inside a repository."""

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
    table_scope: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())


class DorisDdlBackupSchedule(BackupScheduleBase, table=True):
    """Scheduled DDL & Metadata backup (including Schema-only preset) mapped to a CronJob."""

    __tablename__ = "dxc_doris_ddl_backup_schedule"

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
    preset: Literal["full_metadata", "schema_only", "custom"] = Field(
        default="full_metadata", sa_type=String()
    )
    databases: Optional[str] = Field(default=None)
    include_objects: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
    retention_policy: str = Field(default="30d")

    @field_validator("databases", mode="before")
    @classmethod
    def validate_databases(cls, v: Any) -> Optional[str]:
        """Validate optional comma-separated Doris database allowlist."""
        return validate_database_list(v)

    @field_validator("retention_policy", mode="before")
    @classmethod
    def validate_retention(cls, v: Any) -> str:
        """Validate that retention_policy is a valid duration string (e.g. '7d', '30d')."""
        return validate_retention_policy(v, default="30d")


class DorisDdlBackupRecord(BackupRecordBase, table=True):
    """DB-backed record of an Apache Doris DDL & Metadata backup bundle in S3."""

    __tablename__ = "dxc_doris_ddl_backup_record"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    job_name: Optional[str] = Field(default=None)
    preset: str = Field(default="full_metadata")
    databases: list[str] = Field(default_factory=list, sa_type=JSONType())
    include_objects: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
    object_counts: dict[str, int] = Field(default_factory=dict, sa_type=JSONType())
    s3_prefix: Optional[str] = Field(default=None)


class DorisExportSchedule(BackupScheduleBase, table=True):
    """Scheduled Parquet Data Export definition mapped to a Kubernetes CronJob."""

    __tablename__ = "dxc_doris_export_schedule"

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
    table_scope: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
    file_format: Literal["parquet"] = Field(default="parquet", sa_type=String())
    parallelism: int = Field(default=1)
    retention_policy: str = Field(default="30d")

    @field_validator("table_scope", mode="before")
    @classmethod
    def validate_scope(cls, v: Any) -> dict[str, Any]:
        """Validate optional table/partition scope."""
        return validate_table_scope(v)

    @field_validator("parallelism", mode="before")
    @classmethod
    def validate_parallelism(cls, v: Any) -> int:
        """Validate that export parallelism is between 1 and 32."""
        val = int(v if v is not None else 1)
        if val < 1 or val > 32:
            raise ValueError("parallelism must be between 1 and 32")
        return val

    @field_validator("retention_policy", mode="before")
    @classmethod
    def validate_retention(cls, v: Any) -> str:
        """Validate that retention_policy is a valid duration string (e.g. '7d', '30d')."""
        return validate_retention_policy(v, default="30d")


class DorisExportRecord(BackupRecordBase, table=True):
    """DB-backed record of an Apache Doris Parquet Data Export stored in S3."""

    __tablename__ = "dxc_doris_export_record"

    repository_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    job_name: Optional[str] = Field(default=None)
    file_format: str = Field(default="parquet")
    tables: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSONType())
    s3_prefix: Optional[str] = Field(default=None)
