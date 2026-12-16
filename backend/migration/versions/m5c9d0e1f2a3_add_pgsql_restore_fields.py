# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add pgsql restore fields

Revision ID: m5c9d0e1f2a3
Revises: l4b8c9d0e1f2
Create Date: 2026-12-14 13:15:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "m5c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "l4b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add recovery/restore columns to dxc_pgsql_platform."""
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_source_cluster", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_backup_destination", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_s3_storage_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_backup_id", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_target_time", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dxc_pgsql_platform_restore_s3_storage_id",
        "dxc_pgsql_platform",
        "dxc_s3_storage",
        ["restore_s3_storage_id"],
        ["id"],
    )


def downgrade() -> None:
    """Remove recovery/restore columns from dxc_pgsql_platform."""
    op.drop_constraint(
        "fk_dxc_pgsql_platform_restore_s3_storage_id",
        "dxc_pgsql_platform",
        type_="foreignkey",
    )
    op.drop_column("dxc_pgsql_platform", "restore_target_time")
    op.drop_column("dxc_pgsql_platform", "restore_backup_id")
    op.drop_column("dxc_pgsql_platform", "restore_s3_storage_id")
    op.drop_column("dxc_pgsql_platform", "restore_backup_destination")
    op.drop_column("dxc_pgsql_platform", "restore_source_cluster")
