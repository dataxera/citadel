# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""SQLModel definitions for project-scoped WireGuard VPN over HTTPS/WSS."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy_utils import JSONType
from sqlmodel import Field

from citadel.fw.model import Base, ts_now
from citadel.service.base import ProjectScopedBase


class ProjectVpnConfig(Base, table=True):
    """Project-level WireGuard VPN configuration (1:1 with Project)."""

    __tablename__ = "dxc_project_vpn_config"

    project_id: int = Field(foreign_key="dxc_project.id", unique=True, index=True)
    enabled: bool = Field(default=False)
    transport_mode: str = Field(default="wss", sa_type=String(length=32))
    ws_path_prefix: Optional[str] = Field(default=None, sa_type=String(length=512))
    vpn_subnet: str = Field(default="10.250.1.0/24", sa_type=String(length=64))
    service_cidr: Optional[str] = Field(default=None, sa_type=String(length=64))
    pod_cidr: Optional[str] = Field(default=None, sa_type=String(length=64))
    dns_ip: Optional[str] = Field(default=None, sa_type=String(length=64))
    isolate_namespace: bool = Field(default=True)
    extra_allowed_ips: list[str] = Field(default_factory=list, sa_type=JSONType())
    server_public_key: Optional[str] = Field(default=None, sa_type=String(length=128))
    server_private_key: Optional[str] = Field(default=None, sa_type=String(length=512))
    created_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )


class ProjectVpnPeer(ProjectScopedBase, table=True):
    """Developer device peer authorized to connect to a project VPN."""

    __tablename__ = "dxc_project_vpn_peer"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_vpn_peer_project_name"),
        UniqueConstraint("project_id", "assigned_ip", name="uq_vpn_peer_project_ip"),
    )

    name: str = Field(sa_type=String(length=128), index=True)
    user_id: Optional[int] = Field(
        default=None, foreign_key="dxc_user.id", index=True
    )
    owner_username: Optional[str] = Field(default=None, sa_type=String(length=255))
    assigned_ip: str = Field(sa_type=String(length=64))
    public_key: str = Field(sa_type=String(length=128))
    preshared_key: Optional[str] = Field(default=None, sa_type=String(length=512))
    bearer_token_hash: str = Field(sa_type=String(length=128))
    enabled: bool = Field(default=True)
    expires_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True), nullable=True
    )
    last_handshake_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True), nullable=True
    )
    created_at: datetime = Field(
        default_factory=ts_now, sa_type=DateTime(timezone=True)
    )
