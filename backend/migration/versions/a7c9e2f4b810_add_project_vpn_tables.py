# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add project VPN config and peer tables

Revision ID: a7c9e2f4b810
Revises: z9g5a6b7c8d9
Create Date: 2026-12-31 20:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils

# revision identifiers, used by Alembic.
revision: str = "a7c9e2f4b810"
down_revision: Union[str, Sequence[str], None] = ("c8f5a0b3d2e1", "d4e5f6a7b8c0")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_project_vpn_config and dxc_project_vpn_peer tables."""
    op.create_table(
        "dxc_project_vpn_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "transport_mode",
            sa.String(length=32),
            nullable=False,
            server_default="wss",
        ),
        sa.Column("ws_path_prefix", sa.String(length=512), nullable=True),
        sa.Column(
            "vpn_subnet",
            sa.String(length=64),
            nullable=False,
            server_default="10.250.1.0/24",
        ),
        sa.Column("service_cidr", sa.String(length=64), nullable=True),
        sa.Column("pod_cidr", sa.String(length=64), nullable=True),
        sa.Column("dns_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "isolate_namespace", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "extra_allowed_ips",
            sqlalchemy_utils.types.json.JSONType(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("server_public_key", sa.String(length=128), nullable=True),
        sa.Column("server_private_key", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id"),
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_config_project_id"),
        "dxc_project_vpn_config",
        ["project_id"],
        unique=True,
    )

    op.create_table(
        "dxc_project_vpn_peer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("owner_username", sa.String(length=255), nullable=True),
        sa.Column("assigned_ip", sa.String(length=64), nullable=False),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column("preshared_key", sa.String(length=512), nullable=True),
        sa.Column("bearer_token_hash", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_handshake_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["dxc_user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "assigned_ip", name="uq_vpn_peer_project_ip"),
        sa.UniqueConstraint("project_id", "name", name="uq_vpn_peer_project_name"),
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_name"),
        "dxc_project_vpn_peer",
        ["name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_project_id"),
        "dxc_project_vpn_peer",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_user_id"),
        "dxc_project_vpn_peer",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop project VPN tables."""
    op.drop_index(op.f("ix_dxc_project_vpn_peer_user_id"), table_name="dxc_project_vpn_peer")
    op.drop_index(op.f("ix_dxc_project_vpn_peer_project_id"), table_name="dxc_project_vpn_peer")
    op.drop_index(op.f("ix_dxc_project_vpn_peer_name"), table_name="dxc_project_vpn_peer")
    op.drop_table("dxc_project_vpn_peer")
    op.drop_index(
        op.f("ix_dxc_project_vpn_config_project_id"),
        table_name="dxc_project_vpn_config",
    )
    op.drop_table("dxc_project_vpn_config")
