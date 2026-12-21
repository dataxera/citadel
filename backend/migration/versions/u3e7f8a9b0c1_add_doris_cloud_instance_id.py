# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add cloud_instance_id column to dxc_doris_platform

Revision ID: u3e7f8a9b0c1
Revises: t2d6e7f8a9b0
Create Date: 2026-12-21 10:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "u3e7f8a9b0c1"
down_revision: Union[str, None] = "t2d6e7f8a9b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable cloud_instance_id column to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("cloud_instance_id", sa.String(), nullable=True)
        )


def downgrade() -> None:
    """Remove cloud_instance_id column from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_column("cloud_instance_id")
