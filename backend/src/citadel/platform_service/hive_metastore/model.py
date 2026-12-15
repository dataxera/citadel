# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import Field
from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase
from pydantic import model_validator
from typing import Any, Optional


class HiveMetastorePlatform(PlatformBase, PlatformPlacementMixin, table=True):
    __tablename__ = "dxc_hive_metastore_platform"

    replica_count: int = Field(default=1)

    # Resource configuration
    cpu_request: float = Field(default=1.0)
    cpu_limit: float = Field(default=2.0)
    mem_request: float = Field(default=3.0)
    mem_limit: float = Field(default=3.0)

    # Java memory tuning
    jvm_xms_gb: Optional[float] = Field(default=None)
    jvm_xmx_gb: Optional[float] = Field(default=None)
    jvm_max_metaspace_mb: int = Field(default=512)
    jvm_extra_opts: str = Field(default="-XX:+UseG1GC -XX:+UseContainerSupport")

    # Database configuration
    database_id: int = Field(foreign_key="dxc_pgsql_platform.id")

    # S3 Configuration
    s3_storage_id: int = Field(foreign_key="dxc_s3_storage.id")

    # Iceberg configuration
    iceberg_enabled: bool = Field(default=True)

    warehouse_dir: str = Field(default="s3a://metastore/warehouse/")

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default JVM heap sizes from mem_limit."""
        mem_limit = float(data.get("mem_limit") or 3.0)
        metaspace_mb = int(data.get("jvm_max_metaspace_mb") or 512)
        metaspace_gb = metaspace_mb / 1024.0
        out: dict[str, Any] = {}
        xmx = data.get("jvm_xmx_gb")
        if xmx is None:
            xmx = max(0.25, round((mem_limit - metaspace_gb) * 0.8, 2))
            out["jvm_xmx_gb"] = xmx
        if data.get("jvm_xms_gb") is None:
            # Cap default Xms at 0.5 GB (512 MB buffer below schematool's -Xmx1G limit)
            out["jvm_xms_gb"] = min(float(xmx), 0.5)
        return out

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        for k, v in self._compute_memory_defaults(self.model_dump()).items():
            setattr(self, k, v)

    @model_validator(mode="before")
    @classmethod
    def populate_jvm_defaults(cls, data: Any) -> Any:
        """Auto-calculate JVM heap defaults from mem_limit when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "HiveMetastorePlatform":
        """Validates resource requests do not exceed limits."""
        if self.cpu_request > self.cpu_limit:
            raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request > self.mem_limit:
            raise ValueError("Memory request cannot be greater than Memory limit")
        if self.jvm_max_metaspace_mb < 64:
            raise ValueError("JVM MaxMetaspaceSize must be at least 64 MB")
        metaspace_gb = self.jvm_max_metaspace_mb / 1024.0
        if self.jvm_xms_gb is None or self.jvm_xmx_gb is None or self.jvm_xms_gb <= 0 or self.jvm_xmx_gb <= 0:
            raise ValueError("JVM Xms and Xmx must be positive")
        if self.jvm_xms_gb > self.jvm_xmx_gb:
            raise ValueError("JVM Xms cannot be greater than JVM Xmx")
        if self.jvm_xms_gb > 1.0:
            raise ValueError("JVM Xms cannot exceed 1.0 GB (schematool runs with -Xmx1G)")
        if self.jvm_xmx_gb + metaspace_gb > self.mem_limit:
            raise ValueError(
                "JVM max heap (jvm_xmx_gb) + metaspace cannot exceed memory limit"
            )
        return self


class HiveMetastorePlatformState(PlatformStateBase, table=True):
    __tablename__ = "dxc_hive_metastore_platform_state"
    platform_id: int = Field(foreign_key="dxc_hive_metastore_platform.id", index=True)

    hms_uri: Optional[str] = Field(default=None)
    iceberg_uri: Optional[str] = Field(default=None)
