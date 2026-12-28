# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Optional
from sqlmodel import Field
from sqlalchemy_utils import JSONType
from pydantic import field_validator, model_validator
from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase


class KafkaPlatform(PlatformBase, PlatformPlacementMixin, table=True):
    __tablename__ = "dxc_kafka_platform"

    replica_count: int = Field(default=3)

    # Storage configuration
    storage_size: str = Field(default="50Gi")

    # Resource configuration
    cpu_request: float = Field(default=2.0)
    cpu_limit: float = Field(default=4.0)
    mem_request: float = Field(default=8.0)
    mem_limit: float = Field(default=8.0)

    # Java memory tuning (reserve headroom for OS page cache)
    jvm_xms_gb: Optional[float] = Field(default=None)
    jvm_xmx_gb: Optional[float] = Field(default=None)
    jvm_max_direct_memory_gb: Optional[float] = Field(default=None)
    jvm_extra_opts: str = Field(
        default="-XX:+UseG1GC -XX:MaxGCPauseMillis=20 -XX:InitiatingHeapOccupancyPercent=35 -XX:+ExplicitGCInvokesConcurrent"
    )

    enable_loadbalancer: bool = Field(default=False)

    additional_properties: dict[str, str] = Field(
        default_factory=dict,
        sa_type=JSONType(),
        description="Additional properties for Kafka",
    )

    # Disaster Recovery (DR) replica configuration (Strimzi MirrorMaker 2)
    is_replica: bool = Field(default=False)
    replica_source_id: Optional[int] = Field(
        default=None, foreign_key="dxc_kafka_platform.id"
    )
    replication_policy: str = Field(default="identity")
    replica_source_bootstrap: Optional[str] = Field(default=None)
    topics_pattern: str = Field(default=".*")
    topics_exclude_pattern: str = Field(
        default=r".*[\-\.]internal,.*\.replica,__.*,mm2-.*"
    )
    groups_pattern: str = Field(default=".*")
    groups_exclude_pattern: str = Field(
        default=r"console-consumer-.*,connect-.*,__.*"
    )
    sync_group_offsets: bool = Field(default=True)
    mm2_replicas: int = Field(default=1)
    promoted_from_id: Optional[int] = Field(default=None)

    @field_validator("replication_policy")
    @classmethod
    def validate_replication_policy(cls, v: str) -> str:
        """Validates that replication_policy is either 'identity' or 'default'."""
        allowed = {"identity", "default"}
        if v not in allowed:
            raise ValueError(
                f"replication_policy must be one of: {', '.join(sorted(allowed))}"
            )
        return v

    @field_validator("mm2_replicas")
    @classmethod
    def validate_mm2_replicas(cls, v: int) -> int:
        """Validates that mm2_replicas is between 1 and 5."""
        if v < 1 or v > 5:
            raise ValueError("mm2_replicas must be between 1 and 5")
        return v

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default Kafka JVM heap and direct memory sizes from mem_limit."""
        mem_limit = float(data.get("mem_limit") or 8.0)
        out: dict[str, Any] = {}
        xmx = data.get("jvm_xmx_gb")
        if xmx is None:
            xmx = max(0.25, round(mem_limit * 0.5, 2))
            out["jvm_xmx_gb"] = xmx
        if data.get("jvm_xms_gb") is None:
            out["jvm_xms_gb"] = xmx
        if data.get("jvm_max_direct_memory_gb") is None:
            out["jvm_max_direct_memory_gb"] = max(0.25, round(mem_limit * 0.25, 2))
        return out

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        for k, v in self._compute_memory_defaults(self.model_dump()).items():
            setattr(self, k, v)

    @model_validator(mode="before")
    @classmethod
    def populate_jvm_defaults(cls, data: Any) -> Any:
        """Auto-calculate Kafka JVM heap and direct memory defaults from mem_limit when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "KafkaPlatform":
        """Validates resource requests do not exceed limits and replica count is valid."""
        if self.cpu_request > self.cpu_limit:
            raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request > self.mem_limit:
            raise ValueError("Memory request cannot be greater than Memory limit")
        if self.jvm_xms_gb is None or self.jvm_xmx_gb is None or self.jvm_xms_gb <= 0 or self.jvm_xmx_gb <= 0:
            raise ValueError("JVM Xms and Xmx must be positive")
        if self.jvm_xms_gb > self.jvm_xmx_gb:
            raise ValueError("JVM Xms cannot be greater than JVM Xmx")
        if self.jvm_max_direct_memory_gb <= 0:
            raise ValueError("JVM MaxDirectMemorySize must be positive")
        if self.jvm_xmx_gb + self.jvm_max_direct_memory_gb >= self.mem_limit:
            raise ValueError(
                "JVM heap + direct memory must be strictly less than mem_limit to reserve OS page cache"
            )
        if self.replica_count < 1 or self.replica_count > 9:
            raise ValueError("Replica count must be between 1 and 9")
        if self.is_replica:
            if not self.replica_source_id:
                raise ValueError(
                    "replica_source_id is required when is_replica is enabled"
                )
            if self.id is not None and self.replica_source_id == self.id:
                raise ValueError("A Kafka cluster cannot replicate from itself")
        return self


class KafkaPlatformState(PlatformStateBase, table=True):
    __tablename__ = "dxc_kafka_platform_state"
    platform_id: int = Field(foreign_key="dxc_kafka_platform.id", index=True)

    kafka_url: Optional[str] = Field(default=None)
    kafka_url_ipv6: Optional[str] = Field(default=None)
    kafka_external_url: Optional[str] = Field(default=None)
