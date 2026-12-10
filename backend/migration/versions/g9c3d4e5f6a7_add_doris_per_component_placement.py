# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add doris per-component placement fields

Revision ID: g9c3d4e5f6a7
Revises: f8b2c3d4e5f6
Create Date: 2026-12-10 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "g9c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "f8b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add per-component cluster_role and deployment_method columns to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        for comp in ("fe", "be", "ms", "fdb"):
            batch_op.add_column(
                sa.Column(
                    f"{comp}_cluster_role",
                    sqlmodel.sql.sqltypes.AutoString(),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    f"{comp}_deployment_method",
                    sqlmodel.sql.sqltypes.AutoString(),
                    nullable=False,
                    server_default="default",
                )
            )


def downgrade() -> None:
    """Remove per-component cluster_role and deployment_method columns from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        for comp in ("fdb", "ms", "be", "fe"):
            batch_op.drop_column(f"{comp}_deployment_method")
            batch_op.drop_column(f"{comp}_cluster_role")
