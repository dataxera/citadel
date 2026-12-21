# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
import secrets
from typing import Any, Optional
from croniter import croniter
from pydantic import field_validator, model_validator
from sqlmodel import Field
from citadel.platform_service.base import (
    PlatformBase,
    PlatformDeploymentMethod,
    PlatformStateBase,
    deployment_method_sa_type,
)

DORIS_SYSTEM_DATABASES: frozenset[str] = frozenset(
    {"information_schema", "__internal_schema", "mysql"}
)
DORIS_DB_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


class DorisPlatform(PlatformBase, table=True):
    """Configuration model for Apache Doris (coupled FE + BE) platform service."""

    __tablename__ = "dxc_doris_platform"

    fe_replicas: int = Field(default=3)
    be_replicas: int = Field(default=3)
    fe_storage_size: str = Field(default="10Gi")
    be_storage_size: str = Field(default="50Gi")

    # Frontend (FE - Java) resource configuration
    fe_cpu_request: float = Field(default=1.0)
    fe_cpu_limit: float = Field(default=2.0)
    fe_mem_request: float = Field(default=3.0)
    fe_mem_limit: float = Field(default=4.0)
    fe_jvm_xms_gb: Optional[float] = Field(default=None)
    fe_jvm_xmx_gb: Optional[float] = Field(default=None)
    fe_jvm_extra_opts: str = Field(default="-XX:+UseG1GC")

    # Backend (BE - C++) resource configuration
    be_cpu_request: float = Field(default=2.0)
    be_cpu_limit: float = Field(default=4.0)
    be_mem_request: float = Field(default=4.0)
    be_mem_limit: float = Field(default=8.0)
    be_mem_limit_pct: int = Field(default=80)
    be_max_compaction_threads: int = Field(default=4)

    # Per-component Kubernetes placement & affinity
    fe_cluster_role: Optional[str] = Field(default=None, nullable=True)
    fe_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    be_cluster_role: Optional[str] = Field(default=None, nullable=True)
    be_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )

    # Authentication credentials
    admin_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))
    operator_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))

    # Native SQL backup configuration (S3 repository)
    enable_backup: bool = Field(default=False)
    s3_storage_id: Optional[int] = Field(default=None, foreign_key="dxc_s3_storage.id")
    backup_destination: Optional[str] = Field(default=None)
    backup_schedule: str = Field(default="0 2 * * *")
    backup_retention_count: int = Field(default=7)
    backup_databases: Optional[str] = Field(default=None)
    restored_from_id: Optional[int] = Field(default=None)

    @field_validator("backup_destination", mode="before")
    @classmethod
    def validate_backup_destination(cls, v: Any) -> Optional[str]:
        """Validate backup_destination is a valid S3 URI with a bucket name when provided."""
        if v is None:
            return None
        stripped = str(v).strip()
        if not stripped:
            return None
        if not stripped.startswith("s3://"):
            raise ValueError(
                "Backup destination must be a valid S3 URI (starts with s3://)"
            )
        bucket = stripped.removeprefix("s3://").split("/", 1)[0]
        if not bucket:
            raise ValueError("Backup destination must include a bucket name")
        return stripped

    @field_validator("backup_schedule", mode="before")
    @classmethod
    def validate_backup_schedule(cls, v: Any) -> str:
        """Validate backup_schedule is a valid 5-field cron expression."""
        if v is None:
            return "0 2 * * *"
        val = str(v).strip()
        if not val:
            return "0 2 * * *"
        if len(val.split()) != 5 or not croniter.is_valid(val):
            raise ValueError(
                "backup_schedule must be a valid 5-field cron expression (e.g. '0 2 * * *')"
            )
        return val

    @field_validator("backup_retention_count", mode="before")
    @classmethod
    def validate_backup_retention_count(cls, v: Any) -> int:
        """Validate backup_retention_count is between 1 and 365 snapshots."""
        if v is None:
            return 7
        val = int(v)
        if val < 1 or val > 365:
            raise ValueError("backup_retention_count must be between 1 and 365")
        return val

    @field_validator("backup_databases", mode="before")
    @classmethod
    def validate_backup_databases(cls, v: Any) -> Optional[str]:
        """Validate optional comma-separated Doris database allowlist."""
        if v is None:
            return None
        raw = str(v).strip()
        if not raw:
            return None
        deduped: list[str] = []
        seen: set[str] = set()
        for part in raw.split(","):
            db_name = part.strip()
            if not db_name:
                raise ValueError(
                    "backup_databases must not contain empty entries between commas"
                )
            if not DORIS_DB_IDENTIFIER_RE.match(db_name):
                raise ValueError(
                    f"Invalid Doris database name '{db_name}': must match ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
                )
            lowered = db_name.lower()
            if lowered in DORIS_SYSTEM_DATABASES:
                raise ValueError(
                    f"System database '{db_name}' cannot be included in backup_databases"
                )
            if lowered not in seen:
                seen.add(lowered)
                deduped.append(db_name)
        return ",".join(deduped) if deduped else None

    @field_validator("fe_cluster_role", "be_cluster_role", mode="before")
    @classmethod
    def _validate_component_cluster_role(cls, v: Any) -> Optional[str]:
        """Coerce blank component cluster_role strings to None."""
        if v is None:
            return None
        if isinstance(v, str):
            stripped = v.strip()
            return stripped if stripped else None
        return str(v)

    @field_validator("fe_deployment_method", "be_deployment_method", mode="before")
    @classmethod
    def _coerce_component_deployment_method(cls, v: Any) -> PlatformDeploymentMethod:
        """Coerce string values into PlatformDeploymentMethod enum members."""
        if isinstance(v, PlatformDeploymentMethod):
            return v
        if v is None:
            return PlatformDeploymentMethod.DEFAULT
        return PlatformDeploymentMethod(str(v))

    @field_validator("fe_replicas")
    @classmethod
    def validate_fe_replicas(cls, v: int) -> int:
        """Validate that FE replicas is an odd positive number for quorum."""
        if v < 1 or v % 2 == 0:
            raise ValueError("FE replicas must be an odd positive number (1, 3, 5, ...)")
        return v

    @field_validator("be_replicas")
    @classmethod
    def validate_be_replicas(cls, v: int) -> int:
        """Validate that BE replicas is at least 1."""
        if v < 1:
            raise ValueError("BE replicas must be at least 1")
        return v

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default FE JVM heap sizes from fe_mem_limit."""
        fe_mem_limit = float(data.get("fe_mem_limit") or 4.0)
        out: dict[str, Any] = {}
        xmx = data.get("fe_jvm_xmx_gb")
        if xmx is None:
            xmx = max(0.5, round(fe_mem_limit * 0.75, 2))
            out["fe_jvm_xmx_gb"] = xmx
        if data.get("fe_jvm_xms_gb") is None:
            out["fe_jvm_xms_gb"] = xmx
        return out

    def __init__(self, **data: Any) -> None:
        """Initialize model and backfill FE JVM heap defaults."""
        super().__init__(**data)
        for k, v in self._compute_memory_defaults(self.model_dump()).items():
            setattr(self, k, v)

    @model_validator(mode="before")
    @classmethod
    def populate_jvm_defaults(cls, data: Any) -> Any:
        """Auto-calculate FE JVM heap defaults from fe_mem_limit when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "DorisPlatform":
        """Validate that resource requests do not exceed limits and JVM/BE tunables are in range."""
        if self.fe_cpu_request > self.fe_cpu_limit:
            raise ValueError("FE CPU request cannot be greater than FE CPU limit")
        if self.fe_mem_request > self.fe_mem_limit:
            raise ValueError("FE Memory request cannot be greater than FE Memory limit")
        if self.be_cpu_request > self.be_cpu_limit:
            raise ValueError("BE CPU request cannot be greater than BE CPU limit")
        if self.be_mem_request > self.be_mem_limit:
            raise ValueError("BE Memory request cannot be greater than BE Memory limit")
        if (
            self.fe_jvm_xms_gb is None
            or self.fe_jvm_xmx_gb is None
            or self.fe_jvm_xms_gb <= 0
            or self.fe_jvm_xmx_gb <= 0
        ):
            raise ValueError("FE JVM Xms and Xmx must be positive")
        if self.fe_jvm_xms_gb > self.fe_jvm_xmx_gb:
            raise ValueError("FE JVM Xms cannot be greater than FE JVM Xmx")
        if self.fe_jvm_xmx_gb >= self.fe_mem_limit:
            raise ValueError("FE JVM max heap (fe_jvm_xmx_gb) must be less than FE memory limit")
        if not (50 <= self.be_mem_limit_pct <= 90):
            raise ValueError("be_mem_limit_pct must be between 50 and 90")
        if self.be_max_compaction_threads < 1:
            raise ValueError("be_max_compaction_threads must be at least 1")
        if self.enable_backup:
            if self.s3_storage_id is None:
                raise ValueError(
                    "s3_storage_id is required when enable_backup is enabled"
                )
            if not self.backup_destination or not self.backup_destination.strip():
                raise ValueError(
                    "backup_destination is required when enable_backup is enabled"
                )
        return self


class DorisPlatformState(PlatformStateBase, table=True):
    """Runtime state tracking model for Apache Doris platform service."""

    __tablename__ = "dxc_doris_platform_state"
    platform_id: int = Field(foreign_key="dxc_doris_platform.id", index=True)

    query_uri: Optional[str] = Field(default=None)
    fe_http_uri: Optional[str] = Field(default=None)
    admin_user: Optional[str] = Field(default="root")
    admin_password: Optional[str] = Field(default=None)
    operator_user: Optional[str] = Field(default="doris_operator")
    operator_password: Optional[str] = Field(default=None)
