# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add native SQL backup columns to dxc_doris_platform

Revision ID: y7c1d2e3f4a5
Revises: x6b0c1d2e3f4
Create Date: 2026-12-21 21:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "y7c1d2e3f4a5"
down_revision: Union[str, None] = "x6b0c1d2e3f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add native Doris SQL backup and restore lineage columns to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "enable_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("s3_storage_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("backup_destination", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "backup_schedule",
                sa.String(),
                nullable=False,
                server_default="0 2 * * *",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_retention_count",
                sa.Integer(),
                nullable=False,
                server_default="7",
            )
        )
        batch_op.add_column(sa.Column("backup_databases", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("restored_from_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_s3_storage_id",
            "dxc_s3_storage",
            ["s3_storage_id"],
            ["id"],
        )


def downgrade() -> None:
    """Remove native Doris SQL backup and restore lineage columns from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_s3_storage_id", type_="foreignkey"
        )
        batch_op.drop_column("restored_from_id")
        batch_op.drop_column("backup_databases")
        batch_op.drop_column("backup_retention_count")
        batch_op.drop_column("backup_schedule")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("s3_storage_id")
        batch_op.drop_column("enable_backup")
