# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add fdb_operator status columns to dxc_k8s_cluster_status

Revision ID: q9a3b4c5d6e7
Revises: p8f2a3b4c5d6
Create Date: 2026-12-18 16:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "q9a3b4c5d6e7"
down_revision: Union[str, None] = "p8f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add fdb_operator_installed and fdb_operator_version columns."""
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "fdb_operator_installed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column(
                "fdb_operator_version",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=True,
            )
        )


def downgrade() -> None:
    """Drop fdb_operator_installed and fdb_operator_version columns."""
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.drop_column("fdb_operator_version")
        batch_op.drop_column("fdb_operator_installed")
