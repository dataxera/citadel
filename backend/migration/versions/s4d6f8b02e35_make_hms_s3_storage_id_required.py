# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make s3_storage_id required on dxc_hive_metastore_platform

Revision ID: s4d6f8b02e35
Revises: r3c5e7a91d24
Create Date: 2026-12-06 03:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "s4d6f8b02e35"
down_revision: Union[str, Sequence[str], None] = "r3c5e7a91d24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Make s3_storage_id non-nullable on dxc_hive_metastore_platform."""
    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.alter_column(
            "s3_storage_id",
            existing_type=sa.Integer(),
            nullable=False,
        )


def downgrade() -> None:
    """Revert s3_storage_id to nullable on dxc_hive_metastore_platform."""
    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.alter_column(
            "s3_storage_id",
            existing_type=sa.Integer(),
            nullable=True,
        )
