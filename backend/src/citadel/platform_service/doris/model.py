# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
import secrets
from typing import Any, Literal, Optional
from pydantic import field_validator, model_validator
from sqlalchemy import String
from sqlmodel import Field
from citadel.platform_service.base import (
    PlatformBase,
    PlatformDeploymentMethod,
    PlatformStateBase,
    deployment_method_sa_type,
)


_IDENTIFIER_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*$")


class DorisPlatform(PlatformBase, table=True):
    """Configuration model for Apache Doris platform service."""
    __tablename__ = "dxc_doris_platform"

    deployment_mode: Literal["coupled", "decoupled"] = Field(
        default="coupled", sa_type=String()
    )

    fe_replicas: int = Field(default=3)
    be_replicas: int = Field(default=3)
    fe_storage_size: str = Field(default="10Gi")
    be_storage_size: str = Field(default="50Gi")

    # Decoupled Compute-Storage (Disaggregated) configuration
    platform_fdb_id: Optional[int] = Field(
        default=None, foreign_key="dxc_foundationdb_platform.id"
    )
    s3_storage_id: Optional[int] = Field(default=None, foreign_key="dxc_s3_storage.id")
    s3_location: Optional[str] = Field(default=None)
    storage_vault_name: str = Field(default="default_s3_vault")
    compute_group_name: str = Field(default="cg1")

    # MetaService (MS - C++) resource configuration (decoupled mode)
    ms_replicas: int = Field(default=1)
    ms_cpu_request: float = Field(default=0.5)
    ms_cpu_limit: float = Field(default=1.0)
    ms_mem_request: float = Field(default=1.0)
    ms_mem_limit: float = Field(default=2.0)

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
    ms_cluster_role: Optional[str] = Field(default=None, nullable=True)
    ms_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )

    # Authentication credentials
    admin_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))
    operator_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))

    @field_validator(
        "fe_cluster_role",
        "be_cluster_role",
        "ms_cluster_role",
        mode="before",
    )
    @classmethod
    def _validate_component_cluster_role(cls, v: Any) -> Optional[str]:
        """Coerce blank component cluster_role strings to None."""
        if v is None:
            return None
        if isinstance(v, str):
            stripped = v.strip()
            return stripped if stripped else None
        return str(v)

    @field_validator(
        "fe_deployment_method",
        "be_deployment_method",
        "ms_deployment_method",
        mode="before",
    )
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
        """Validates that FE replicas is an odd positive number for quorum."""
        if v < 1 or v % 2 == 0:
            raise ValueError("FE replicas must be an odd positive number (1, 3, 5, ...)")
        return v

    @field_validator("be_replicas")
    @classmethod
    def validate_be_replicas(cls, v: int) -> int:
        """Validates that BE replicas is at least 1."""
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
        """Validates that resource requests do not exceed resource limits for FE and BE."""
        if self.fe_cpu_request > self.fe_cpu_limit:
            raise ValueError("FE CPU request cannot be greater than FE CPU limit")
        if self.fe_mem_request > self.fe_mem_limit:
            raise ValueError("FE Memory request cannot be greater than FE Memory limit")
        if self.be_cpu_request > self.be_cpu_limit:
            raise ValueError("BE CPU request cannot be greater than BE CPU limit")
        if self.be_mem_request > self.be_mem_limit:
            raise ValueError("BE Memory request cannot be greater than BE Memory limit")
        if self.fe_jvm_xms_gb is None or self.fe_jvm_xmx_gb is None or self.fe_jvm_xms_gb <= 0 or self.fe_jvm_xmx_gb <= 0:
            raise ValueError("FE JVM Xms and Xmx must be positive")
        if self.fe_jvm_xms_gb > self.fe_jvm_xmx_gb:
            raise ValueError("FE JVM Xms cannot be greater than FE JVM Xmx")
        if self.fe_jvm_xmx_gb >= self.fe_mem_limit:
            raise ValueError("FE JVM max heap (fe_jvm_xmx_gb) must be less than FE memory limit")
        if not (50 <= self.be_mem_limit_pct <= 90):
            raise ValueError("be_mem_limit_pct must be between 50 and 90")
        if self.be_max_compaction_threads < 1:
            raise ValueError("be_max_compaction_threads must be at least 1")
        if self.deployment_mode == "decoupled":
            if self.platform_fdb_id is None:
                raise ValueError("platform_fdb_id is required for decoupled mode")
            if self.s3_storage_id is None:
                raise ValueError("s3_storage_id is required for decoupled mode")
            if not self.s3_location or not self.s3_location.strip():
                raise ValueError("s3_location is required for decoupled mode")
            loc = self.s3_location.strip()
            if not loc.startswith("s3://") or loc == "s3://" or not loc[5:].split("/", 1)[0]:
                raise ValueError(
                    "s3_location must be a valid S3 URI (e.g. s3://bucket/prefix)"
                )
            if not _IDENTIFIER_RE.match(self.compute_group_name or ""):
                raise ValueError(
                    "compute_group_name must start with a letter and contain only letters, digits, or underscores"
                )
            if not _IDENTIFIER_RE.match(self.storage_vault_name or ""):
                raise ValueError(
                    "storage_vault_name must start with a letter and contain only letters, digits, or underscores"
                )
            if self.ms_replicas < 1:
                raise ValueError("MetaService replicas must be at least 1")
            if self.ms_cpu_request > self.ms_cpu_limit:
                raise ValueError("MetaService CPU request cannot be greater than limit")
            if self.ms_mem_request > self.ms_mem_limit:
                raise ValueError("MetaService Memory request cannot be greater than limit")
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
