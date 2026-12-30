# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import Field
from sqlalchemy_utils import JSONType
from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase
from pydantic import model_validator, BaseModel, field_validator, ConfigDict
from typing import Optional, Any


class NifiRoleMapping(BaseModel):
    """
    Mapping of external identity to NiFi role.
    """
    entity: str
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        valid_roles = ["Admin", "Reader"]
        if v not in valid_roles:
            raise ValueError(f"Invalid role: {v}. Must be one of {valid_roles}")
        return v


class NifiPlatform(PlatformBase, PlatformPlacementMixin, table=True):
    __tablename__ = "dxc_nifi_platform"
    model_config = ConfigDict(validate_assignment=True)

    replica_count: int = Field(default=1)

    # Resource configuration
    cpu_request: float = Field(default=2.0)
    cpu_limit: float = Field(default=4.0)
    mem_request: float = Field(default=8.0)
    mem_limit: float = Field(default=8.0)

    storage_size: str = Field(default="50Gi")

    # Java memory & repository tuning
    jvm_xms_gb: Optional[float] = Field(default=None)
    jvm_xmx_gb: Optional[float] = Field(default=None)
    jvm_max_direct_memory_gb: Optional[float] = Field(default=None)
    jvm_extra_opts: str = Field(default="-XX:+UseG1GC")
    content_repo_max_usage_pct: int = Field(default=50)
    provenance_max_storage_size: str = Field(default="10 GB")

    # Internal-only encrypted NiFi sensitive properties key (hidden from UI forms, preserved on backup/restore)
    sensitive_props_key: Optional[str] = Field(default=None)
    # Internal-only encrypted single-user admin password (used when LDAP is disabled)
    admin_password: Optional[str] = Field(default=None)

    auth_role_mapping: list[dict] = Field(default_factory=list, sa_type=JSONType())

    additional_properties: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())

    @field_validator("auth_role_mapping", mode="before")
    @classmethod
    def validate_auth_role_mapping(cls, v: Any) -> list[dict]:
        if isinstance(v, list):
            res = []
            for item in v:
                if isinstance(item, dict):
                    res.append(NifiRoleMapping(**item).model_dump())
                elif isinstance(item, NifiRoleMapping):
                    res.append(item.model_dump())
                else:
                    res.append(item)
            return res
        return v

    @staticmethod
    def _compute_memory_defaults(data: dict[str, Any]) -> dict[str, Any]:
        """Compute default NiFi JVM heap and direct memory sizes from mem_limit."""
        mem_limit = float(data.get("mem_limit") or 8.0)
        out: dict[str, Any] = {}
        xmx = data.get("jvm_xmx_gb")
        if xmx is None:
            xmx = max(0.25, round(mem_limit * 0.625, 2))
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
        """Auto-calculate NiFi JVM heap and direct memory defaults from mem_limit when omitted."""
        if isinstance(data, dict):
            data.update(cls._compute_memory_defaults(data))
        return data

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "NifiPlatform":
        """Validate that request limit is not greater than resource limit"""
        if self.cpu_request is not None and self.cpu_limit is not None:
            if self.cpu_request > self.cpu_limit:
                raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request is not None and self.mem_limit is not None:
            if self.mem_request > self.mem_limit:
                raise ValueError("Memory request cannot be greater than Memory limit")
        if self.jvm_xms_gb is not None and self.jvm_xms_gb <= 0:
            raise ValueError("JVM Xms and Xmx must be positive")
        if self.jvm_xmx_gb is not None and self.jvm_xmx_gb <= 0:
            raise ValueError("JVM Xms and Xmx must be positive")
        if (
            self.jvm_xms_gb is not None
            and self.jvm_xmx_gb is not None
            and self.jvm_xms_gb > self.jvm_xmx_gb
        ):
            raise ValueError("JVM Xms cannot be greater than JVM Xmx")
        if self.jvm_max_direct_memory_gb is not None and self.jvm_max_direct_memory_gb <= 0:
            raise ValueError("JVM MaxDirectMemorySize must be positive")
        if (
            self.mem_limit is not None
            and self.jvm_xmx_gb is not None
            and self.jvm_max_direct_memory_gb is not None
            and (self.jvm_xmx_gb + self.jvm_max_direct_memory_gb > self.mem_limit)
        ):
            raise ValueError(
                "JVM heap + direct memory cannot exceed memory limit"
            )
        if self.content_repo_max_usage_pct is not None and not (10 <= self.content_repo_max_usage_pct <= 90):
            raise ValueError("content_repo_max_usage_pct must be between 10 and 90")
        return self



class NifiPlatformState(PlatformStateBase, table=True):
    __tablename__ = "dxc_nifi_platform_state"
    platform_id: int = Field(foreign_key="dxc_nifi_platform.id", index=True)

    nifi_uri: Optional[str] = Field(default=None)
