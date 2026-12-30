# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import Field
from sqlalchemy_utils import JSONType
from citadel.platform_service.base import (
    PlatformBase,
    PlatformDeploymentMethod,
    PlatformStateBase,
    coerce_deployment_method,
    deployment_method_sa_type,
    validate_optional_cluster_role,
)
from pydantic import field_validator, model_validator
import secrets
from typing import Optional, Any
import json



_TRINO_DATASIZE_UNITS: tuple[tuple[str, int], ...] = (
    ("pib", 1024**5),
    ("tib", 1024**4),
    ("gib", 1024**3),
    ("mib", 1024**2),
    ("kib", 1024),
    ("pb", 1024**5),
    ("tb", 1024**4),
    ("gb", 1024**3),
    ("mb", 1024**2),
    ("kb", 1024),
    ("pi", 1024**5),
    ("ti", 1024**4),
    ("gi", 1024**3),
    ("mi", 1024**2),
    ("ki", 1024),
    ("p", 1024**5),
    ("t", 1024**4),
    ("g", 1024**3),
    ("m", 1024**2),
    ("k", 1024),
    ("b", 1),
)


def parse_trino_datasize_to_bytes(res: str | None) -> int:
    """Parse a Trino DataSize string (e.g. '8GB', '704MB') into bytes using binary (1024-based) units."""
    if not res:
        return 0
    val = str(res).strip()
    if not val:
        return 0
    lowered = val.lower()
    for suffix, multiplier in _TRINO_DATASIZE_UNITS:
        if lowered.endswith(suffix):
            num_part = val[: -len(suffix)].strip()
            try:
                parsed = float(num_part)
            except ValueError:
                return 0
            return int(parsed * multiplier) if parsed > 0 else 0
    try:
        parsed = float(val)
    except ValueError:
        return 0
    return int(parsed) if parsed > 0 else 0


def get_default_rules() -> dict[str, Any]:
    return {
        "catalogs": [
            {
                "catalog": ".*",
                "allow": "all"
            }
        ]
    }


class TrinoPlatform(PlatformBase, table=True):
    __tablename__ = "dxc_trino_platform"

    replica_count: int = Field(default=2)

    # Worker resource configuration
    cpu_request: float = Field(default=4.0)
    cpu_limit: float = Field(default=8.0)
    mem_request: float = Field(default=16.0)
    mem_limit: float = Field(default=16.0)
    worker_jvm_xms_gb: Optional[float] = Field(default=None)
    worker_jvm_xmx_gb: Optional[float] = Field(default=None)

    # Coordinator resource configuration
    coordinator_cpu_request: float = Field(default=2.0)
    coordinator_cpu_limit: float = Field(default=4.0)
    coordinator_mem_request: float = Field(default=8.0)
    coordinator_mem_limit: float = Field(default=8.0)
    coordinator_jvm_xms_gb: Optional[float] = Field(default=None)
    coordinator_jvm_xmx_gb: Optional[float] = Field(default=None)
    include_coordinator: bool = Field(default=False)

    # Trino JVM & query memory tuning
    jvm_extra_opts: str = Field(
        default="-XX:+UseG1GC -XX:G1HeapRegionSize=32M -XX:+ExplicitGCInvokesConcurrent"
    )
    query_max_memory: str = Field(default="16GB")
    query_max_memory_per_node: Optional[str] = Field(default=None)
    memory_heap_headroom_per_node: Optional[str] = Field(default=None)

    # Network exposure configuration
    enable_loadbalancer: bool = Field(default=True)

    # HMS configuration
    hms_ids: list[int] = Field(default_factory=list, sa_type=JSONType())

    # Database sources for Trino catalog
    database_source_ids: list[int] = Field(default_factory=list, sa_type=JSONType())

    admin_password: Optional[str] = Field(default=None)
    # Keystore / truststore password for JKS TLS certificates and Hadoop credential store
    jks_password: Optional[str] = Field(default=None)

    # Internal communication secret (required when auth is enabled)
    internal_shared_secret: str = Field(default_factory=lambda: secrets.token_hex(32))

    # Per-component Kubernetes placement & affinity
    coordinator_cluster_role: Optional[str] = Field(default=None, nullable=True)
    coordinator_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    worker_cluster_role: Optional[str] = Field(default=None, nullable=True)
    worker_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )

    @field_validator("coordinator_cluster_role", "worker_cluster_role", mode="before")
    @classmethod
    def _validate_component_cluster_role(cls, v: Any) -> Optional[str]:
        """Coerce blank component cluster_role strings to None."""
        return validate_optional_cluster_role(v)

    @field_validator(
        "coordinator_deployment_method", "worker_deployment_method", mode="before"
    )
    @classmethod
    def _coerce_component_deployment_method(cls, v: Any) -> PlatformDeploymentMethod:
        """Coerce string values into PlatformDeploymentMethod enum members."""
        return coerce_deployment_method(v)

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default Trino coordinator/worker JVM and query memory settings."""
        mem_limit = float(data.get("mem_limit") or 16.0)
        coord_mem_limit = float(data.get("coordinator_mem_limit") or 8.0)
        out: dict[str, Any] = {}
        w_xmx = data.get("worker_jvm_xmx_gb")
        if w_xmx is None:
            w_xmx = max(0.1, round(mem_limit * 0.6875, 2))
            out["worker_jvm_xmx_gb"] = w_xmx
        if data.get("worker_jvm_xms_gb") is None:
            out["worker_jvm_xms_gb"] = w_xmx
        c_xmx = data.get("coordinator_jvm_xmx_gb")
        if c_xmx is None:
            c_xmx = max(0.1, round(coord_mem_limit * 0.75, 2))
            out["coordinator_jvm_xmx_gb"] = c_xmx
        if data.get("coordinator_jvm_xms_gb") is None:
            out["coordinator_jvm_xms_gb"] = c_xmx
        w_xmx_f = float(w_xmx)
        w_xmx_mib = int(w_xmx_f * 1024)
        headroom = data.get("memory_heap_headroom_per_node")
        if headroom is None:
            if w_xmx_f >= 4.0:
                headroom = f"{max(1, round(w_xmx_f * 0.27))}GB"
            else:
                headroom = f"{max(64, int(w_xmx_mib * 0.25))}MB"
            out["memory_heap_headroom_per_node"] = headroom
        if data.get("query_max_memory_per_node") is None:
            headroom_mib = parse_trino_datasize_to_bytes(headroom) / (1024 * 1024)
            remaining_mib = max(1, int(w_xmx_mib - headroom_mib))
            if remaining_mib >= 1024 and remaining_mib % 1024 == 0:
                out["query_max_memory_per_node"] = f"{remaining_mib // 1024}GB"
            else:
                out["query_max_memory_per_node"] = f"{remaining_mib}MB"
        return out

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        for k, v in self._compute_memory_defaults(self.model_dump()).items():
            setattr(self, k, v)

    @model_validator(mode="before")
    @classmethod
    def populate_jvm_defaults(cls, data: Any) -> Any:
        """Auto-calculate Trino coordinator/worker JVM and query memory defaults when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "TrinoPlatform":
        """Validate CPU, memory, JVM heap, and Trino query memory limits."""
        if self.cpu_request > self.cpu_limit:
            raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request > self.mem_limit:
            raise ValueError("Memory request cannot be greater than Memory limit")
        if self.coordinator_cpu_request > self.coordinator_cpu_limit:
            raise ValueError("Coordinator CPU request cannot be greater than CPU limit")
        if self.coordinator_mem_request > self.coordinator_mem_limit:
            raise ValueError("Coordinator Memory request cannot be greater than Memory limit")
        if self.worker_jvm_xms_gb is None or self.worker_jvm_xmx_gb is None or self.worker_jvm_xms_gb <= 0 or self.worker_jvm_xmx_gb <= 0:
            raise ValueError("Worker JVM Xms and Xmx must be positive")
        if self.worker_jvm_xms_gb > self.worker_jvm_xmx_gb:
            raise ValueError("Worker JVM Xms cannot be greater than Worker JVM Xmx")
        if self.worker_jvm_xmx_gb >= self.mem_limit:
            raise ValueError("Worker JVM max heap (worker_jvm_xmx_gb) must be less than Worker memory limit")
        if self.coordinator_jvm_xms_gb <= 0 or self.coordinator_jvm_xmx_gb <= 0:
            raise ValueError("Coordinator JVM Xms and Xmx must be positive")
        if self.coordinator_jvm_xms_gb > self.coordinator_jvm_xmx_gb:
            raise ValueError("Coordinator JVM Xms cannot be greater than Coordinator JVM Xmx")
        if self.coordinator_jvm_xmx_gb >= self.coordinator_mem_limit:
            raise ValueError("Coordinator JVM max heap must be less than Coordinator memory limit")

        q_per_node_bytes = parse_trino_datasize_to_bytes(self.query_max_memory_per_node)
        headroom_bytes = parse_trino_datasize_to_bytes(self.memory_heap_headroom_per_node)
        if q_per_node_bytes <= 0 or headroom_bytes <= 0:
            raise ValueError("query_max_memory_per_node and memory_heap_headroom_per_node must be positive memory sizes")
        # Template renders -Xmx{{ (worker_jvm_xmx_gb * 1024) | int }}m, so validate against truncated MiB.
        worker_xmx_bytes = int(self.worker_jvm_xmx_gb * 1024) * 1024 * 1024
        if q_per_node_bytes + headroom_bytes > worker_xmx_bytes:
            raise ValueError(
                "query_max_memory_per_node + memory_heap_headroom_per_node cannot exceed worker_jvm_xmx_gb"
            )
        return self

    rules: Optional[dict[str, Any]] = Field(default_factory=get_default_rules, sa_type=JSONType())

    @model_validator(mode="before")
    @classmethod
    def parse_rules(cls, data: Any) -> Any:
        if isinstance(data, dict) and "rules" in data:
            rules_val = data["rules"]
            if isinstance(rules_val, str) and rules_val.strip():
                try:
                    data["rules"] = json.loads(rules_val)
                except Exception as e:
                    raise ValueError(f"rules must be valid JSON: {e}")
        return data

    @model_validator(mode="after")
    def validate_catalogs(self) -> "TrinoPlatform":
        """
        Ensure that at least one catalog is defined.
        """
        # At least one catalog check
        if not (self.hms_ids or self.database_source_ids):
            raise ValueError(
                "At least one catalog (Hive Metastore or Database Source) must be defined"
            )

        return self


class TrinoPlatformState(PlatformStateBase, table=True):
    __tablename__ = "dxc_trino_platform_state"
    platform_id: int = Field(foreign_key="dxc_trino_platform.id", index=True)

    trino_uri: Optional[str] = Field(default=None)
