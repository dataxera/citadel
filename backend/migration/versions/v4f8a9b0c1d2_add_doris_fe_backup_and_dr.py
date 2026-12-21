# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add FE metadata backup and DR standby columns to dxc_doris_platform

Revision ID: v4f8a9b0c1d2
Revises: u3e7f8a9b0c1
Create Date: 2026-12-21 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "v4f8a9b0c1d2"
down_revision: Union[str, None] = "u3e7f8a9b0c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add FE metadata backup and DR standby/recovery columns to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "enable_fe_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column("fe_backup_s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("fe_backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "fe_backup_schedule",
                sa.String(),
                nullable=False,
                server_default="*/15 * * * *",
            )
        )
        batch_op.add_column(
            sa.Column(
                "fe_backup_retention_count",
                sa.Integer(),
                nullable=False,
                server_default="24",
            )
        )
        batch_op.add_column(
            sa.Column(
                "is_dr_standby",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("dr_source_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("promoted_from_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("restore_fe_snapshot_id", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_fe_s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_fe_backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "restore_recovery_mode",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column("restore_recovery_journal_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_fe_backup_s3_storage_id",
            "dxc_s3_storage",
            ["fe_backup_s3_storage_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_dr_source_id",
            "dxc_doris_platform",
            ["dr_source_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_restore_fe_s3_storage_id",
            "dxc_s3_storage",
            ["restore_fe_s3_storage_id"],
            ["id"],
        )


def downgrade() -> None:
    """Remove FE metadata backup and DR standby/recovery columns from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_restore_fe_s3_storage_id", type_="foreignkey"
        )
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_dr_source_id", type_="foreignkey"
        )
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_fe_backup_s3_storage_id", type_="foreignkey"
        )
        batch_op.drop_column("restore_recovery_journal_id")
        batch_op.drop_column("restore_recovery_mode")
        batch_op.drop_column("restore_fe_backup_destination")
        batch_op.drop_column("restore_fe_s3_storage_id")
        batch_op.drop_column("restore_fe_snapshot_id")
        batch_op.drop_column("promoted_from_id")
        batch_op.drop_column("dr_source_id")
        batch_op.drop_column("is_dr_standby")
        batch_op.drop_column("fe_backup_retention_count")
        batch_op.drop_column("fe_backup_schedule")
        batch_op.drop_column("fe_backup_destination")
        batch_op.drop_column("fe_backup_s3_storage_id")
        batch_op.drop_column("enable_fe_backup")
