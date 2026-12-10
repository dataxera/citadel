# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""extract foundationdb into standalone platform service

Revision ID: h0d4e5f6a7b8
Revises: g9c3d4e5f6a7
Create Date: 2026-12-10 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "h0d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "g9c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create FoundationDB tables and replace embedded FDB fields on Doris with platform_fdb_id."""
    op.create_table(
        "dxc_foundationdb_platform",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "deployment_method",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="default",
        ),
        sa.Column(
            "redundancy_mode",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="double",
        ),
        sa.Column(
            "cluster_controller_count", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("log_count", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("storage_count", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("stateless_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "storage_size",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="10Gi",
        ),
        sa.Column("cpu_request", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("cpu_limit", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("mem_request", sa.Float(), nullable=False, server_default="2.0"),
        sa.Column("mem_limit", sa.Float(), nullable=False, server_default="4.0"),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_foundationdb_platform_name"),
        "dxc_foundationdb_platform",
        ["name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_foundationdb_platform_project_id"),
        "dxc_foundationdb_platform",
        ["project_id"],
        unique=False,
    )

    op.create_table(
        "dxc_foundationdb_platform_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("platform_id", sa.Integer(), nullable=False),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("message", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("last_heartbeat", sa.DateTime(timezone=True), nullable=True),
        sa.Column("node_ports", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column(
            "cluster_nodes", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column("extra_data", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("config_map_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("namespace", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "connection_string", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.ForeignKeyConstraint(["platform_id"], ["dxc_foundationdb_platform.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_foundationdb_platform_state_platform_id"),
        "dxc_foundationdb_platform_state",
        ["platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_foundationdb_platform_state_status"),
        "dxc_foundationdb_platform_state",
        ["status"],
        unique=False,
    )

    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(sa.Column("platform_fdb_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_platform_fdb_id",
            "dxc_foundationdb_platform",
            ["platform_fdb_id"],
            ["id"],
        )
        for col in (
            "fdb_deployment_method",
            "fdb_cluster_role",
            "fdb_mem_limit",
            "fdb_mem_request",
            "fdb_cpu_limit",
            "fdb_cpu_request",
            "fdb_storage_size",
            "fdb_replicas",
        ):
            batch_op.drop_column(col)


def downgrade() -> None:
    """Restore embedded FDB fields on Doris and drop FoundationDB tables."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("fdb_replicas", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column(
                "fdb_storage_size",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="10Gi",
            )
        )
        batch_op.add_column(
            sa.Column(
                "fdb_cpu_request", sa.Float(), nullable=False, server_default="0.5"
            )
        )
        batch_op.add_column(
            sa.Column("fdb_cpu_limit", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column(
                "fdb_mem_request", sa.Float(), nullable=False, server_default="2.0"
            )
        )
        batch_op.add_column(
            sa.Column("fdb_mem_limit", sa.Float(), nullable=False, server_default="4.0")
        )
        batch_op.add_column(
            sa.Column(
                "fdb_cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True
            )
        )
        batch_op.add_column(
            sa.Column(
                "fdb_deployment_method",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="default",
            )
        )
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_platform_fdb_id", type_="foreignkey"
        )
        batch_op.drop_column("platform_fdb_id")

    op.drop_index(
        op.f("ix_dxc_foundationdb_platform_state_status"),
        table_name="dxc_foundationdb_platform_state",
    )
    op.drop_index(
        op.f("ix_dxc_foundationdb_platform_state_platform_id"),
        table_name="dxc_foundationdb_platform_state",
    )
    op.drop_table("dxc_foundationdb_platform_state")
    op.drop_index(
        op.f("ix_dxc_foundationdb_platform_project_id"),
        table_name="dxc_foundationdb_platform",
    )
    op.drop_index(
        op.f("ix_dxc_foundationdb_platform_name"),
        table_name="dxc_foundationdb_platform",
    )
    op.drop_table("dxc_foundationdb_platform")
