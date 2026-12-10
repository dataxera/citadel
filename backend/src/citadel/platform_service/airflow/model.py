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
from citadel.crypto import generate_fernet_key
import secrets
from typing import Optional, Any


class AirflowRoleMapping(BaseModel):
    """
    Mapping of LDAP username to Airflow role.
    """
    entity: str = Field(description="Username (e.g. jdoe)")
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        valid_roles = ["Admin", "User", "Op", "Viewer", "Public"]
        if v not in valid_roles:
            raise ValueError(f"Invalid role: {v}. Must be one of {valid_roles}")
        return v


class AirflowPlatform(PlatformBase, table=True):
    """
    Apache Airflow platform configuration.
    """
    __tablename__ = "dxc_airflow_platform"
    model_config = ConfigDict(validate_assignment=True)

    # Load example DAGs/data
    load_examples: bool = Field(default=False)

    # S3 Storage for remote logging (no PVC)
    s3_storage_id: Optional[int] = Field(default=None, foreign_key="dxc_s3_storage.id")
    logs_s3_bucket: str = Field(default="")

    # Internal secrets
    # Initial password for the 'admin' user created by createUserJob
    admin_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))
    # Fernet key for encrypting connections/variables in the database
    fernet_key: str = Field(default_factory=generate_fernet_key)
    # Webserver secret key for Airflow 3+ JWT signing
    webserver_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    # Redis broker password for Celery executor
    redis_password: str = Field(default_factory=lambda: secrets.token_urlsafe(16))

    # PostgreSQL dependency (mandatory for Airflow metadata)
    platform_pgsql_id: int = Field(foreign_key="dxc_pgsql_platform.id")

    # Auth Role Mapping (LDAP username to Airflow)
    auth_role_mapping: list[dict] = Field(
        default_factory=list,
        sa_type=JSONType(),
        description="Mapping of usernames (e.g. jdoe) to Airflow roles.",
    )

    # DAGs git-sync configuration
    dags_git_sync_enabled: bool = Field(default=False)
    git_repo_id: Optional[int] = Field(default=None, foreign_key="dxc_git_repo.id")
    dags_git_branch: str = Field(default="main")
    dags_git_subpath: str = Field(default="dags")

    # Replica scaling configuration
    web_replicas: int = Field(default=1)
    worker_replicas: int = Field(default=1)

    # Worker storage configuration
    worker_storage_size: str = Field(default="20Gi")

    # Web (apiServer) resource configuration
    web_cpu_request: float = Field(default=0.5)
    web_cpu_limit: float = Field(default=2.0)
    web_mem_request: float = Field(default=2.0)
    web_mem_limit: float = Field(default=4.0)

    # Worker (workers.celery) resource configuration
    worker_cpu_request: float = Field(default=2.0)
    worker_cpu_limit: float = Field(default=4.0)
    worker_mem_request: float = Field(default=4.0)
    worker_mem_limit: float = Field(default=8.0)
    worker_concurrency: int = Field(default=4)
    parallelism: int = Field(default=16)

    # Scheduler resource configuration
    scheduler_cpu_request: float = Field(default=0.5)
    scheduler_cpu_limit: float = Field(default=2.0)
    scheduler_mem_request: float = Field(default=2.0)
    scheduler_mem_limit: float = Field(default=4.0)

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

    @field_validator("web_replicas")
    @classmethod
    def validate_web_replicas(cls, v: int) -> int:
        """Validate that web_replicas is at least 1."""
        if v < 1:
            raise ValueError("Web Replicas must be at least 1")
        return v

    @field_validator("worker_replicas")
    @classmethod
    def validate_worker_replicas(cls, v: int) -> int:
        """Validate that worker_replicas is at least 1."""
        if v < 1:
            raise ValueError("Worker Replicas must be at least 1")
        return v

    @field_validator("auth_role_mapping", mode="before")
    @classmethod
    def validate_auth_role_mapping(cls, v: Any) -> list[dict]:
        if isinstance(v, list):
            res = []
            for item in v:
                if isinstance(item, dict):
                    res.append(AirflowRoleMapping(**item).model_dump())
                elif isinstance(item, AirflowRoleMapping):
                    res.append(item.model_dump())
                else:
                    res.append(item)
            return res
        return v

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "AirflowPlatform":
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
        if (
            self.parallelism is not None
            and self.worker_concurrency is not None
            and self.parallelism < self.worker_concurrency
        ):
            raise ValueError("parallelism must be at least worker_concurrency")
        return self


class AirflowPlatformState(PlatformStateBase, table=True):
    """
    Apache Airflow platform state.
    """
    __tablename__ = "dxc_airflow_platform_state"
    platform_id: int = Field(foreign_key="dxc_airflow_platform.id", index=True)

    airflow_uri: Optional[str] = Field(default=None)
    airflow_uri_ipv6: Optional[str] = Field(default=None)

    admin_user: Optional[str] = Field(default=None)
    admin_password: Optional[str] = Field(default=None)
