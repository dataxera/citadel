# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Optional
from pydantic import field_validator, model_validator
from sqlalchemy_utils import JSONType
from sqlmodel import Field
from citadel.platform_service.base import PlatformBase, PlatformPlacementMixin, PlatformStateBase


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

    @model_validator(mode="after")
    def validate_configuration(self) -> "CustomAppPlatform":
        """Validate resource limits."""
        if self.cpu_request is not None and self.cpu_limit is not None:
            if self.cpu_request > self.cpu_limit:
                raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request is not None and self.mem_limit is not None:
            if self.mem_request > self.mem_limit:
                raise ValueError("Memory request cannot be greater than Memory limit")
        return self


class CustomAppPlatformState(PlatformStateBase, table=True):
    """Custom App platform deployment state."""

    __tablename__ = "dxc_custom_app_platform_state"
    platform_id: int = Field(foreign_key="dxc_custom_app_platform.id", index=True)

    app_uri: Optional[str] = Field(default=None)
