# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, field_validator, model_validator
from sqlalchemy_utils import JSONType
from sqlmodel import Field
from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase


def _sanitize_port_name(name: str) -> str:
    """Sanitize a Kubernetes Service port name to RFC 1123 label format."""
    cleaned = re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-")
    return cleaned[:15] or "port"


class LoadBalancerPortMapping(BaseModel):
    """Port forwarding mapping for a LoadBalancer Service."""

    name: Optional[str] = Field(
        default=None,
        description="Optional port name (auto-generated if omitted).",
    )
    port: int = Field(description="External port exposed on the LoadBalancer.")
    target_port: Optional[int] = Field(
        default=None,
        description="Container port to forward traffic to (defaults to port).",
    )
    protocol: Literal["TCP", "UDP"] = Field(default="TCP")

    @field_validator("port")
    @classmethod
    def validate_port(cls, v: int) -> int:
        """Validate external port is in 1..65535."""
        if v < 1 or v > 65535:
            raise ValueError(f"Port {v} must be between 1 and 65535")
        return v

    @field_validator("target_port")
    @classmethod
    def validate_target_port(cls, v: Optional[int]) -> Optional[int]:
        """Validate target_port is in 1..65535 when provided."""
        if v is not None and (v < 1 or v > 65535):
            raise ValueError(f"Target port {v} must be between 1 and 65535")
        return v

    @model_validator(mode="after")
    def set_defaults(self) -> "LoadBalancerPortMapping":
        """Populate default target_port and sanitized port name."""
        if self.target_port is None:
            self.target_port = self.port
        if not self.name or not self.name.strip():
            self.name = _sanitize_port_name(f"{self.protocol.lower()}-{self.port}")
        else:
            self.name = _sanitize_port_name(self.name)
        return self


class CustomAppPlatform(PlatformBase, PlatformPlacementMixin, table=True):
    """Custom single-container web application platform configuration."""

    __tablename__ = "dxc_custom_app_platform"

    container_url: str = Field(
        description="Container image URL (e.g. nginx:1.27 or ghcr.io/org/app:v1.0.0)"
    )
    http_port: int = Field(
        default=8080,
        description="Container port for HTTP ingress traffic.",
    )
    replicas: int = Field(
        default=1,
        description="Number of pod replicas to run.",
    )
    command: Optional[str] = Field(
        default=None,
        nullable=True,
        description="Optional container entrypoint command override.",
    )
    args: Optional[str] = Field(
        default=None,
        nullable=True,
        description="Optional container arguments override.",
    )
    env_vars: dict[str, Any] = Field(
        default_factory=dict,
        sa_type=JSONType(),
        description="Non-secret environment variables.",
    )
    env_secrets: dict[str, str] = Field(
        default_factory=dict,
        sa_type=JSONType(),
        description="Secret environment variables (encrypted at rest).",
    )
    enable_load_balancer: bool = Field(
        default=False,
        description="Expose selected ports externally via a Kubernetes LoadBalancer Service.",
    )
    load_balancer_ports: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_type=JSONType(),
        description="List of port mappings forwarded by the LoadBalancer.",
    )

    # Resource configuration
    cpu_request: float = Field(default=0.25)
    cpu_limit: float = Field(default=1.0)
    mem_request: float = Field(default=0.5)
    mem_limit: float = Field(default=2.0)

    @field_validator("container_url")
    @classmethod
    def validate_container_url(cls, v: str) -> str:
        """Ensure container_url is non-empty."""
        if not v or not v.strip():
            raise ValueError("Container URL cannot be empty")
        return v.strip()

    @field_validator("http_port")
    @classmethod
    def validate_http_port(cls, v: int) -> int:
        """Ensure http_port is a valid TCP port."""
        if v < 1 or v > 65535:
            raise ValueError("HTTP port must be between 1 and 65535")
        return v

    @field_validator("replicas")
    @classmethod
    def validate_replicas(cls, v: int) -> int:
        """Ensure replicas is at least 1."""
        if v < 1:
            raise ValueError("Replicas must be at least 1")
        return v

    @field_validator("env_vars", "env_secrets", mode="before")
    @classmethod
    def coerce_env_dicts(cls, v: Any) -> dict[str, Any]:
        """Coerce None to an empty dict for environment variable maps."""
        if v is None:
            return {}
        return v

    @field_validator("load_balancer_ports", mode="before")
    @classmethod
    def validate_load_balancer_ports(cls, v: Any) -> list[dict[str, Any]]:
        """Validate and normalize LoadBalancer port mapping entries."""
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("load_balancer_ports must be a list")
        normalized: list[dict[str, Any]] = []
        for item in v:
            if isinstance(item, LoadBalancerPortMapping):
                normalized.append(item.model_dump())
            elif isinstance(item, dict):
                normalized.append(LoadBalancerPortMapping(**item).model_dump())
            else:
                raise ValueError("Each LoadBalancer port entry must be an object")
        return normalized

    @model_validator(mode="after")
    def validate_configuration(self) -> "CustomAppPlatform":
        """Validate resource limits and LoadBalancer port requirements."""
        if self.cpu_request is not None and self.cpu_limit is not None:
            if self.cpu_request > self.cpu_limit:
                raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request is not None and self.mem_limit is not None:
            if self.mem_request > self.mem_limit:
                raise ValueError("Memory request cannot be greater than Memory limit")

        if self.enable_load_balancer:
            if not self.load_balancer_ports:
                raise ValueError(
                    "At least one LoadBalancer port mapping is required when LoadBalancer is enabled"
                )
            seen_ports: set[tuple[int, str]] = set()
            for entry in self.load_balancer_ports:
                key = (int(entry["port"]), str(entry.get("protocol", "TCP")))
                if key in seen_ports:
                    raise ValueError(
                        f"Duplicate LoadBalancer port {key[0]}/{key[1]}"
                    )
                seen_ports.add(key)
        return self


class CustomAppPlatformState(PlatformStateBase, table=True):
    """Custom App platform deployment state."""

    __tablename__ = "dxc_custom_app_platform_state"
    platform_id: int = Field(foreign_key="dxc_custom_app_platform.id", index=True)

    app_uri: Optional[str] = Field(default=None)
    load_balancer_ips: list[str] = Field(default_factory=list, sa_type=JSONType())
