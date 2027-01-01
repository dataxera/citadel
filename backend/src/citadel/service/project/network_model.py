# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""SQLModel definitions for project-scoped Kubernetes NetworkPolicy isolation and whitelist rules."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String
from sqlmodel import Field

from citadel.fw.model import Base, ts_now
from citadel.service.base import ProjectScopedBase


class ProjectNetworkConfig(Base, table=True):
    """Project-level Kubernetes namespace isolation settings (1:1 with Project)."""

    __tablename__ = "dxc_project_network_config"

    project_id: int = Field(foreign_key="dxc_project.id", unique=True, index=True)
    isolate_namespaces: bool = Field(default=True)
    allow_system_namespaces: bool = Field(default=True)
    created_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )


class ProjectNetworkRule(ProjectScopedBase, table=True):
    """Ingress whitelist rule allowing a source namespace to connect to a project."""

    __tablename__ = "dxc_project_network_rule"

    source_project_id: Optional[int] = Field(
        default=None, foreign_key="dxc_project.id", index=True, nullable=True
    )
    source_cluster_id: Optional[int] = Field(
        default=None, foreign_key="dxc_k8s_cluster.id", index=True, nullable=True
    )
    source_namespace: str = Field(sa_type=String(length=63), index=True)
    protocol: str = Field(default="ANY", sa_type=String(length=16))
    port: Optional[int] = Field(default=None, nullable=True)
    enabled: bool = Field(default=True)
    description: Optional[str] = Field(
        default="", sa_type=String(length=255), nullable=True
    )
    created_by: Optional[str] = Field(
        default=None, sa_type=String(length=255), nullable=True
    )
    created_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )
