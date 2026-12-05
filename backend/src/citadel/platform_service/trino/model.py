# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import Field
from sqlalchemy_utils import JSONType
from citadel.platform_service.base import PlatformBase, PlatformStateBase
from pydantic import model_validator
import secrets
from typing import Optional, Any
import json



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

    replica_count: int = Field(default=1)

    # Resource configuration
    cpu_request: float = Field(default=0.5)
    cpu_limit: float = Field(default=2.0)
    mem_request: float = Field(default=2.0)
    mem_limit: float = Field(default=4.0)

    # Network exposure configuration
    enable_loadbalancer: bool = Field(default=True)

    # HMS configuration
    hms_ids: list[int] = Field(default_factory=list, sa_type=JSONType())

    # Database sources for Trino catalog
    database_source_ids: list[int] = Field(default_factory=list, sa_type=JSONType())

    admin_password: Optional[str] = Field(default=None)

    # Internal communication secret (required when auth is enabled)
    internal_shared_secret: str = Field(default_factory=lambda: secrets.token_hex(32))

    @model_validator(mode="after")
    def validate_resource_limits(self) -> "TrinoPlatform":
        if self.cpu_request > self.cpu_limit:
            raise ValueError("CPU request cannot be greater than CPU limit")
        if self.mem_request > self.mem_limit:
            raise ValueError("Memory request cannot be greater than Memory limit")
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
