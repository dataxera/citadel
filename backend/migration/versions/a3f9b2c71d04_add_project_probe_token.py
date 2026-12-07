# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add probe_token to dxc_project

Revision ID: a3f9b2c71d04
Revises: z2e8a9c14f03
Create Date: 2026-12-08 07:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a3f9b2c71d04"
down_revision: Union[str, Sequence[str], None] = "z2e8a9c14f03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add probe_token column to dxc_project."""
    with op.batch_alter_table("dxc_project") as batch_op:
        batch_op.add_column(
            sa.Column("probe_token", sa.String(), nullable=True)
        )


def downgrade() -> None:
    """Remove probe_token column from dxc_project."""
    with op.batch_alter_table("dxc_project") as batch_op:
        batch_op.drop_column("probe_token")
