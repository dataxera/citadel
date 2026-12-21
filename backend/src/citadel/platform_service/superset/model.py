# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import Field
from sqlalchemy_utils import JSONType
from pydantic import model_validator, BaseModel, field_validator, ConfigDict
from citadel.platform_service.base import (
    PlatformBase,
    PlatformDeploymentMethod,
    PlatformStateBase,
    coerce_deployment_method,
    deployment_method_sa_type,
    validate_optional_cluster_role,
)
import secrets
from typing import Optional, Any


class SupersetRoleMapping(BaseModel):
    """
    Mapping of LDAP username to Superset role.
    """
    entity: str = Field(description="Username (e.g. jdoe)")
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        valid_roles = ["Admin", "Alpha", "Gamma", "sql_lab", "Public"]
        if v not in valid_roles:
            raise ValueError(f"Invalid role: {v}. Must be one of {valid_roles}")
        return v


class SupersetPlatform(PlatformBase, table=True):
    """
    Apache Superset platform configuration.
    """
    __tablename__ = "dxc_superset_platform"
    model_config = ConfigDict(validate_assignment=True)

    # Internal secrets
    # Initial password for the 'admin' user created by init job
    admin_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))
    # SUPERSET_SECRET_KEY for flask-session and encryption
    superset_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))

    sqllab_enabled: bool = Field(default=True)
    load_examples: bool = Field(default=False)

    # PostgreSQL dependency (mandatory for Superset metadata)
    platform_pgsql_id: int = Field(foreign_key="dxc_pgsql_platform.id")
    

    # Data Source selection (to be automatically created in Superset)
    database_source_ids: list[int] = Field(default_factory=list, sa_type=JSONType())
    trino_ids: list[int] = Field(default_factory=list, sa_type=JSONType())
    doris_ids: list[int] = Field(default_factory=list, sa_type=JSONType())
    doris_disaggregated_ids: list[int] = Field(
        default_factory=list, sa_type=JSONType()
    )

    # Auth Role Mapping (LDAP username to Superset)
    auth_role_mapping: list[dict] = Field(
        default_factory=list,
        sa_type=JSONType(),
        description="Mapping of usernames (e.g. jdoe) to Superset roles."
    )

    # Web (supersetNode) resource configuration
    web_cpu_request: float = Field(default=0.5)
    web_cpu_limit: float = Field(default=2.0)
    web_mem_request: float = Field(default=2.0)
    web_mem_limit: float = Field(default=4.0)

    # Worker (supersetWorker) resource configuration
    worker_cpu_request: float = Field(default=1.0)
    worker_cpu_limit: float = Field(default=3.0)
    worker_mem_request: float = Field(default=4.0)
    worker_mem_limit: float = Field(default=8.0)
    worker_concurrency: int = Field(default=2)
    worker_max_tasks_per_child: int = Field(default=100)

    # Scheduler (supersetCeleryBeat) resource configuration
    scheduler_cpu_request: float = Field(default=0.25)
    scheduler_cpu_limit: float = Field(default=1.0)
    scheduler_mem_request: float = Field(default=0.5)
    scheduler_mem_limit: float = Field(default=1.0)

    # Per-component Kubernetes placement & affinity
    web_cluster_role: Optional[str] = Field(default=None, nullable=True)
    web_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    worker_cluster_role: Optional[str] = Field(default=None, nullable=True)
    worker_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )
    scheduler_cluster_role: Optional[str] = Field(default=None, nullable=True)
    scheduler_deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT, sa_type=deployment_method_sa_type()
    )

    @field_validator(
        "web_cluster_role",
        "worker_cluster_role",
        "scheduler_cluster_role",
        mode="before",
    )
    @classmethod
    def _validate_component_cluster_role(cls, v: Any) -> Optional[str]:
        """Coerce blank component cluster_role strings to None."""
        return validate_optional_cluster_role(v)

    @field_validator(
        "web_deployment_method",
        "worker_deployment_method",
        "scheduler_deployment_method",
        mode="before",
    )
    @classmethod
    def _coerce_component_deployment_method(cls, v: Any) -> PlatformDeploymentMethod:
        """Coerce string values into PlatformDeploymentMethod enum members."""
        return coerce_deployment_method(v)

    @field_validator(
        "database_source_ids",
        "trino_ids",
        "doris_ids",
        "doris_disaggregated_ids",
        mode="before",
    )
    @classmethod
    def validate_id_lists(cls, v: Any) -> list[int]:
        """Ensure None is coerced to an empty list."""
        if v is None:
            return []
        return v

    @field_validator("auth_role_mapping", mode="before")
    @classmethod
    def validate_auth_role_mapping(cls, v: Any) -> list[dict]:
        """Validate auth role mappings and coerce None to an empty list."""
        if v is None:
            return []
        if isinstance(v, list):
            res = []
            for item in v:
                if isinstance(item, dict):
                    # Validate against model
                    res.append(SupersetRoleMapping(**item).model_dump())
                elif isinstance(item, SupersetRoleMapping):
                    res.append(item.model_dump())
                else:
                    res.append(item)
            return res
        return v

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "SupersetPlatform":
        """Validate that CPU and memory requests do not exceed limits for web, worker, and scheduler."""
        components = [
            ("Web", "web"),
            ("Worker", "worker"),
            ("Scheduler", "scheduler"),
        ]
        for label, prefix in components:
            cpu_req = getattr(self, f"{prefix}_cpu_request", None)
            cpu_lim = getattr(self, f"{prefix}_cpu_limit", None)
            mem_req = getattr(self, f"{prefix}_mem_request", None)
            mem_lim = getattr(self, f"{prefix}_mem_limit", None)
            if cpu_req is not None and cpu_lim is not None and cpu_req > cpu_lim:
                raise ValueError(f"{label} CPU request cannot be greater than {label} CPU limit")
            if mem_req is not None and mem_lim is not None and mem_req > mem_lim:
                raise ValueError(f"{label} Memory request cannot be greater than {label} Memory limit")
        if self.worker_concurrency is not None and self.worker_concurrency < 1:
            raise ValueError("worker_concurrency must be at least 1")
        if self.worker_max_tasks_per_child is not None and self.worker_max_tasks_per_child < 1:
            raise ValueError("worker_max_tasks_per_child must be at least 1")
        return self


class SupersetPlatformState(PlatformStateBase, table=True):
    """
    Apache Superset platform state.
    """
    __tablename__ = "dxc_superset_platform_state"
    platform_id: int = Field(foreign_key="dxc_superset_platform.id", index=True)

    superset_uri: Optional[str] = Field(default=None)
    superset_uri_ipv6: Optional[str] = Field(default=None)

    admin_user: Optional[str] = Field(default=None)
    admin_password: Optional[str] = Field(default=None)
