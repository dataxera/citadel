# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add doris decoupled fields

Revision ID: e7a1b2c3d4e5
Revises: d6e0f3a14c37
Create Date: 2026-12-10 08:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "e7a1b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "d6e0f3a14c37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add decoupled compute-storage columns to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "deployment_mode",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="coupled",
            )
        )
        batch_op.add_column(
            sa.Column("s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("s3_bucket", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "s3_prefix",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="doris",
            )
        )
        batch_op.add_column(
            sa.Column(
                "storage_vault_name",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="default_s3_vault",
            )
        )
        batch_op.add_column(
            sa.Column(
                "compute_group_name",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="cg1",
            )
        )
        batch_op.add_column(
            sa.Column("ms_replicas", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("ms_cpu_request", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column("ms_cpu_limit", sa.Float(), nullable=False, server_default="2.0")
        )
        batch_op.add_column(
            sa.Column("ms_mem_request", sa.Float(), nullable=False, server_default="2.0")
        )
        batch_op.add_column(
            sa.Column("ms_mem_limit", sa.Float(), nullable=False, server_default="4.0")
        )
        batch_op.add_column(
            sa.Column("fdb_replicas", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column(
                "fdb_storage_size",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="20Gi",
            )
        )
        batch_op.add_column(
            sa.Column("fdb_cpu_request", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column("fdb_cpu_limit", sa.Float(), nullable=False, server_default="2.0")
        )
        batch_op.add_column(
            sa.Column("fdb_mem_request", sa.Float(), nullable=False, server_default="4.0")
        )
        batch_op.add_column(
            sa.Column("fdb_mem_limit", sa.Float(), nullable=False, server_default="4.0")
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_s3_storage_id",
            "dxc_s3_storage",
            ["s3_storage_id"],
            ["id"],
        )


def downgrade() -> None:
    """Remove decoupled compute-storage columns from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_s3_storage_id", type_="foreignkey"
        )
        batch_op.drop_column("fdb_mem_limit")
        batch_op.drop_column("fdb_mem_request")
        batch_op.drop_column("fdb_cpu_limit")
        batch_op.drop_column("fdb_cpu_request")
        batch_op.drop_column("fdb_storage_size")
        batch_op.drop_column("fdb_replicas")
        batch_op.drop_column("ms_mem_limit")
        batch_op.drop_column("ms_mem_request")
        batch_op.drop_column("ms_cpu_limit")
        batch_op.drop_column("ms_cpu_request")
        batch_op.drop_column("ms_replicas")
        batch_op.drop_column("compute_group_name")
        batch_op.drop_column("storage_vault_name")
        batch_op.drop_column("s3_prefix")
        batch_op.drop_column("s3_bucket")
        batch_op.drop_column("s3_storage_id")
        batch_op.drop_column("deployment_mode")
