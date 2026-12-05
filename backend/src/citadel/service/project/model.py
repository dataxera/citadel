# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Optional
from pydantic import field_validator
from sqlmodel import Field
from sqlalchemy import String
from sqlalchemy_utils import JSONType
from citadel.service import NamedBase


class Project(NamedBase, table=True):
    __tablename__ = "dxc_project"
    description: str = Field(default="", nullable=True)
    k8s_namespace: Optional[str] = Field(
        default=None, sa_type=String(length=32), nullable=True
    )
    k8s_cluster_id: int = Field(foreign_key="dxc_k8s_cluster.id")
    ldap_config_id: Optional[int] = Field(
        default=None, foreign_key="dxc_ldap_config.id"
    )
    smtp_config_id: Optional[int] = Field(
        default=None, foreign_key="dxc_smtp_config.id"
    )
    ingress_domain: Optional[str] = Field(
        default=None, sa_type=String(length=255), nullable=True
    )
    stack_id: Optional[int] = Field(
        default=None, foreign_key="dxc_stack.id", index=True
    )
    container_registry_ids: list[int] = Field(
        default_factory=list, sa_type=JSONType()
    )
    trusted_cert_ids: list[int] = Field(
        default_factory=list, sa_type=JSONType()
    )
    sync_state: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())

    @field_validator("container_registry_ids", "trusted_cert_ids", mode="before")
    @classmethod
    def validate_id_lists(cls, v: Any) -> list[int]:
        """Ensure None is coerced to an empty list."""
        if v is None:
            return []
        return v


