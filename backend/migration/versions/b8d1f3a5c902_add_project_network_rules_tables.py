# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add project network config and whitelist rules tables

Revision ID: b8d1f3a5c902
Revises: a7c9e2f4b810
Create Date: 2027-01-01 07:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils

# revision identifiers, used by Alembic.
revision: str = "b8d1f3a5c902"
down_revision: Union[str, Sequence[str], None] = "a7c9e2f4b810"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_project_network_config and dxc_project_network_rule tables."""
    op.create_table(
        "dxc_project_network_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column(
            "isolate_namespaces",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "allow_system_namespaces",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_project_network_config_project_id"),
        "dxc_project_network_config",
        ["project_id"],
        unique=True,
    )

    op.create_table(
        "dxc_project_network_rule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("source_project_id", sa.Integer(), nullable=True),
        sa.Column("source_cluster_id", sa.Integer(), nullable=True),
        sa.Column("source_namespace", sa.String(length=63), nullable=False),
        sa.Column(
            "protocol",
            sa.String(length=16),
            nullable=False,
            server_default="ANY",
        ),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["source_project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["source_cluster_id"], ["dxc_k8s_cluster.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_project_id"),
        "dxc_project_network_rule",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_project_id"),
        "dxc_project_network_rule",
        ["source_project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_cluster_id"),
        "dxc_project_network_rule",
        ["source_cluster_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_namespace"),
        "dxc_project_network_rule",
        ["source_namespace"],
        unique=False,
    )


def downgrade() -> None:
    """Drop dxc_project_network_rule and dxc_project_network_config tables."""
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_namespace"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_cluster_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_project_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_project_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_table("dxc_project_network_rule")

    op.drop_index(
        op.f("ix_dxc_project_network_config_project_id"),
        table_name="dxc_project_network_config",
    )
    op.drop_table("dxc_project_network_config")
