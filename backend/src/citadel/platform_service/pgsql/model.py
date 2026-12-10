# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Literal, Optional

from pydantic import field_validator, model_validator
from sqlmodel import Field

from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase
from citadel.service.k8s_cluster.service import parse_k8s_bytes_to_gib


class PgSqlPlatform(PlatformBase, PlatformPlacementMixin, table=True):
    __tablename__ = "dxc_pgsql_platform"

    instances: int = Field(default=3)
    storage_size: str = Field(default="5Gi")


    # Resource configuration (sized for 1GB metadata DB)
    cpu_request: float = Field(default=0.5)
    cpu_limit: float = Field(default=1.0)
    mem_request: float = Field(default=2.0)
    mem_limit: float = Field(default=2.0)

    # PostgreSQL memory tuning parameters
    pg_shared_buffers: Optional[str] = Field(default=None)
    pg_effective_cache_size: Optional[str] = Field(default=None)
    pg_work_mem: str = Field(default="8MB")
    pg_maintenance_work_mem: str = Field(default="128MB")
    pg_max_connections: int = Field(default=100)

    # Backup configuration (using Barman Cloud Object Store)
    enable_backup: bool = Field(default=False)
    backup_schedule: str = Field(default="0 0 * * *")
    backup_destination: str | None = Field(default=None)
    backup_retention_policy: str = Field(default="30d")
    s3_storage_id: int | None = Field(default=None, foreign_key="dxc_s3_storage.id")

    # PgBouncer configuration (always enabled)
    pgbouncer_pool_mode: str = Field(default="transaction")
    pgbouncer_pool_size: int = Field(default=50)

    # Network exposure configuration
    enable_loadbalancer: bool = Field(default=False)

    @field_validator("pgbouncer_pool_mode")
    @classmethod
    def validate_pgbouncer_pool_mode(cls, v: str) -> str:
        """Validates that pgbouncer_pool_mode is one of the allowed PgBouncer pool modes."""
        allowed = {"session", "transaction", "statement"}
        if v not in allowed:
            raise ValueError(
                f"pgbouncer_pool_mode must be one of: {', '.join(sorted(allowed))}"
            )
        return v

    @field_validator("backup_destination")
    @classmethod
    def validate_backup_destination(cls, v: str | None) -> str | None:
        """Validates that backup_destination is a valid S3 URI when provided."""
        if v:
            if not v.startswith("s3://"):
                raise ValueError(
                    "Backup destination must be a valid S3 URI (starts with s3://)"
                )
            if v == "s3://":
                raise ValueError("Backup destination must include a bucket name")
        return v

    @field_validator("instances")
    @classmethod
    def validate_instances(cls, v: int) -> int:
        """Validates that instances count is a positive odd number."""
        if v < 1 or v % 2 == 0:
            raise ValueError("Instances must be an odd number (1, 3, 5, ...)")
        return v

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default pg_shared_buffers and pg_effective_cache_size from mem_limit."""
        mem_limit = data.get("mem_limit")
        if mem_limit is None:
            mem_limit = 2.0
        out: dict[str, Any] = {}
        if data.get("pg_shared_buffers") is None:
            out["pg_shared_buffers"] = f"{max(64, int(float(mem_limit) * 0.25 * 1024))}MB"
        if data.get("pg_effective_cache_size") is None:
            out["pg_effective_cache_size"] = f"{max(128, int(float(mem_limit) * 0.75 * 1024))}MB"
        return out

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        for k, v in self._compute_memory_defaults(self.model_dump()).items():
            setattr(self, k, v)

    @model_validator(mode="before")
    @classmethod
    def populate_pg_memory_defaults(cls, data: Any) -> Any:
        """Auto-calculate pg_shared_buffers and pg_effective_cache_size from mem_limit when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "PgSqlPlatform":
        """Validates that resource requests do not exceed their respective limits."""
        if self.cpu_request > self.cpu_limit:
            raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request > self.mem_limit:
            raise ValueError("Memory request cannot be greater than Memory limit")
        if self.pg_max_connections < 10:
            raise ValueError("pg_max_connections must be at least 10")
        shared_gib = parse_k8s_bytes_to_gib(self.pg_shared_buffers)
        if shared_gib <= 0:
            raise ValueError("pg_shared_buffers must be a valid positive memory size (e.g. 512MB)")
        if shared_gib > self.mem_limit * 0.5:
            raise ValueError("pg_shared_buffers cannot exceed 50% of mem_limit")
        return self


class PgSqlPlatformState(PlatformStateBase, table=True):
    __tablename__ = "dxc_pgsql_platform_state"
    platform_id: int = Field(foreign_key="dxc_pgsql_platform.id", index=True)

    db_user: Optional[str] = Field(default=None)
    db_pass: Optional[str] = Field(default=None)
    db_name: Optional[str] = Field(default=None)
    db_ca_crt: Optional[str] = Field(default=None)
