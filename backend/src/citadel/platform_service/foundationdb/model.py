# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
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


class FoundationDBPlatform(PlatformBase, table=True):
    """Configuration model for FoundationDB platform service."""

    __tablename__ = "dxc_foundationdb_platform"

    redundancy_mode: Literal["double"] = Field(
        default="double", sa_type=String()
    )

    # Cluster Controller processes
    cluster_controller_count: int = Field(default=3)
    controller_cpu_request: float = Field(default=0.25)
    controller_cpu_limit: float = Field(default=0.5)
    controller_mem_request: float = Field(default=0.5)
    controller_mem_limit: float = Field(default=1.0)

    # Log processes
    log_count: int = Field(default=3)
    log_cpu_request: float = Field(default=0.5)
    log_cpu_limit: float = Field(default=1.0)
    log_mem_request: float = Field(default=2.0)
    log_mem_limit: float = Field(default=4.0)
    log_storage_size: str = Field(default="10Gi")

    # Storage processes
    storage_count: int = Field(default=3)
    storage_cpu_request: float = Field(default=0.5)
    storage_cpu_limit: float = Field(default=1.0)
    storage_mem_request: float = Field(default=2.0)
    storage_mem_limit: float = Field(default=4.0)
    storage_size: str = Field(default="10Gi")

    # Stateless processes
    stateless_count: int = Field(default=1)
    stateless_cpu_request: float = Field(default=0.5)
    stateless_cpu_limit: float = Field(default=1.0)
    stateless_mem_request: float = Field(default=1.0)
    stateless_mem_limit: float = Field(default=2.0)

    # Per-component Kubernetes placement & affinity
    controller_cluster_role: Optional[str] = Field(default=None, nullable=True)
    controller_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    log_cluster_role: Optional[str] = Field(default=None, nullable=True)
    log_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    storage_cluster_role: Optional[str] = Field(default=None, nullable=True)
    storage_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    stateless_cluster_role: Optional[str] = Field(default=None, nullable=True)
    stateless_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )

    # Backup configuration (FoundationDB Operator FoundationDBBackup + on-demand snapshots)
    enable_backup: bool = Field(default=False)
    backup_destination: Optional[str] = Field(default=None)
    s3_storage_id: Optional[int] = Field(default=None, foreign_key="dxc_s3_storage.id")
    backup_snapshot_period_seconds: int = Field(default=86400)
    backup_agent_count: int = Field(default=2)
    backup_state: str = Field(default="Running")

    # Restore bootstrap configuration (internal, set on restored clusters)
    restore_source_cluster: Optional[str] = Field(default=None)
    restore_backup_destination: Optional[str] = Field(default=None)
    restore_s3_storage_id: Optional[int] = Field(
        default=None, foreign_key="dxc_s3_storage.id"
    )
    restore_backup_name: Optional[str] = Field(default=None)
    restore_key_ranges: Optional[str] = Field(default=None)

    # Disaster Recovery (DR) replica configuration
    is_replica: bool = Field(default=False)
    replica_source_id: Optional[int] = Field(
        default=None, foreign_key="dxc_foundationdb_platform.id"
    )
    dr_tag: str = Field(default="default")
    dr_agent_count: int = Field(default=2)
    replica_source_connection_string: Optional[str] = Field(default=None)
    promoted_from_id: Optional[int] = Field(default=None)

    @field_validator("backup_destination", "restore_backup_destination")
    @classmethod
    def validate_backup_destination(cls, v: Optional[str]) -> Optional[str]:
        """Validate that backup_destination is a valid S3 URI when provided."""
        if v is None:
            return None
        stripped = v.strip()
        if not stripped:
            return None
        if not stripped.startswith("s3://"):
            raise ValueError(
                "Backup destination must be a valid S3 URI (starts with s3://)"
            )
        if stripped == "s3://" or not stripped.removeprefix("s3://").split("/", 1)[0]:
            raise ValueError("Backup destination must include a bucket name")
        return stripped

    @field_validator("backup_snapshot_period_seconds", mode="before")
    @classmethod
    def validate_backup_snapshot_period_seconds(cls, v: Any) -> int:
        """Validate continuous backup snapshot interval in seconds."""
        if v is None:
            return 86400
        val = int(v)
        if val < 60:
            raise ValueError("backup_snapshot_period_seconds must be at least 60 seconds")
        return val

    @field_validator("backup_agent_count", mode="before")
    @classmethod
    def validate_backup_agent_count(cls, v: Any) -> int:
        """Validate backup agent replica count."""
        if v is None:
            return 2
        val = int(v)
        if val < 1 or val > 16:
            raise ValueError("backup_agent_count must be between 1 and 16")
        return val

    @field_validator("backup_state", mode="before")
    @classmethod
    def validate_backup_state(cls, v: Any) -> str:
        """Validate FoundationDBBackup desired backupState."""
        if v is None or (isinstance(v, str) and not v.strip()):
            return "Running"
        allowed = {"Running", "Paused", "Stopped"}
        if str(v) not in allowed:
            raise ValueError("backup_state must be one of: Running, Paused, Stopped")
        return str(v)

    @field_validator("dr_tag", mode="before")
    @classmethod
    def validate_dr_tag(cls, v: Any) -> str:
        """Validate FoundationDB DR tag against a strict safe character allow-list."""
        if v is None or (isinstance(v, str) and not v.strip()):
            return "default"
        tag = str(v).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", tag):
            raise ValueError(
                "dr_tag must be 1-32 alphanumeric, hyphen, or underscore characters"
            )
        return tag

    @field_validator("dr_agent_count", mode="before")
    @classmethod
    def validate_dr_agent_count(cls, v: Any) -> int:
        """Validate dr_agent replica count."""
        if v is None:
            return 2
        val = int(v)
        if val < 1 or val > 8:
            raise ValueError("dr_agent_count must be between 1 and 8")
        return val

    @field_validator("replica_source_connection_string", mode="before")
    @classmethod
    def validate_replica_source_connection_string(cls, v: Any) -> Optional[str]:
        """Validate optional source FoundationDB cluster connection string format."""
        if v is None:
            return None
        stripped = str(v).strip()
        if not stripped:
            return None
        if not re.fullmatch(
            r"[A-Za-z0-9_]+:[A-Za-z0-9_]+@[A-Za-z0-9._:\[\]-]+(,[A-Za-z0-9._:\[\]-]+)*",
            stripped,
        ):
            raise ValueError(
                "replica_source_connection_string must be a valid FoundationDB cluster connection string (description:id@host:port,...)"
            )
        return stripped

    @field_validator(
        "controller_cluster_role",
        "log_cluster_role",
        "storage_cluster_role",
        "stateless_cluster_role",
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
        "controller_deployment_method",
        "log_deployment_method",
        "storage_deployment_method",
        "stateless_deployment_method",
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

    @model_validator(mode="after")
    def validate_resources_and_counts(self) -> "FoundationDBPlatform":
        """Validate process counts and per-component CPU/memory resource limits."""
        if self.cluster_controller_count < 1:
            raise ValueError("cluster_controller_count must be at least 1")
        if self.log_count < 3:
            raise ValueError("log_count must be at least 3 for double redundancy coordinator quorum")
        if self.storage_count < 2:
            raise ValueError("storage_count must be at least 2 for double redundancy")
        if self.stateless_count < -1 or self.stateless_count == 0:
            raise ValueError("stateless_count must be -1 (auto) or at least 1")

        for prefix, label in (
            ("controller", "Cluster Controller"),
            ("log", "Log"),
            ("storage", "Storage"),
            ("stateless", "Stateless"),
        ):
            if getattr(self, f"{prefix}_cpu_request") > getattr(self, f"{prefix}_cpu_limit"):
                raise ValueError(f"{label} CPU request cannot be greater than CPU limit")
            if getattr(self, f"{prefix}_mem_request") > getattr(self, f"{prefix}_mem_limit"):
                raise ValueError(f"{label} Memory request cannot be greater than Memory limit")

        if self.is_replica:
            if not self.replica_source_id and not self.replica_source_connection_string:
                raise ValueError("replica_source_id is required when is_replica is enabled")
            if self.id is not None and self.replica_source_id == self.id:
                raise ValueError("A FoundationDB cluster cannot replicate from itself")
            if self.enable_backup:
                raise ValueError(
                    "Continuous backups must be disabled while the cluster is a DR replica"
                )
        return self


class FoundationDBPlatformState(PlatformStateBase, table=True):
    """Runtime state tracking model for FoundationDB platform service."""

    __tablename__ = "dxc_foundationdb_platform_state"
    platform_id: int = Field(foreign_key="dxc_foundationdb_platform.id", index=True)

    config_map_name: Optional[str] = Field(default=None)
    namespace: Optional[str] = Field(default=None)
    connection_string: Optional[str] = Field(default=None)
