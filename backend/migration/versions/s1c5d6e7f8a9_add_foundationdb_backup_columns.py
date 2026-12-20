# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add backup and restore columns to dxc_foundationdb_platform

Revision ID: s1c5d6e7f8a9
Revises: r0b4c5d6e7f8
Create Date: 2026-12-20 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "s1c5d6e7f8a9"
down_revision: Union[str, None] = "r0b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add S3 backup and restore configuration columns to dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "enable_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "backup_snapshot_period_seconds",
                sa.Integer(),
                nullable=False,
                server_default="86400",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_agent_count",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_state",
                sa.String(),
                nullable=False,
                server_default="Running",
            )
        )
        batch_op.add_column(
            sa.Column("restore_source_cluster", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_backup_name", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_key_ranges", sa.String(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_fdb_s3_storage_id",
            "dxc_s3_storage",
            ["s3_storage_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_fdb_restore_s3_storage_id",
            "dxc_s3_storage",
            ["restore_s3_storage_id"],
            ["id"],
        )


def downgrade() -> None:
    """Remove S3 backup and restore configuration columns from dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.drop_constraint("fk_fdb_restore_s3_storage_id", type_="foreignkey")
        batch_op.drop_constraint("fk_fdb_s3_storage_id", type_="foreignkey")
        batch_op.drop_column("restore_key_ranges")
        batch_op.drop_column("restore_backup_name")
        batch_op.drop_column("restore_s3_storage_id")
        batch_op.drop_column("restore_backup_destination")
        batch_op.drop_column("restore_source_cluster")
        batch_op.drop_column("backup_state")
        batch_op.drop_column("backup_agent_count")
        batch_op.drop_column("backup_snapshot_period_seconds")
        batch_op.drop_column("s3_storage_id")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("enable_backup")
