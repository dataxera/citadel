# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add pvcs_details column to dxc_k8s_cluster_status

Revision ID: r0b4c5d6e7f8
Revises: q9a3b4c5d6e7
Create Date: 2026-12-20 16:08:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "r0b4c5d6e7f8"
down_revision: Union[str, None] = "q9a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add pvcs_details JSON column to dxc_k8s_cluster_status."""
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "pvcs_details",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )


def downgrade() -> None:
    """Remove pvcs_details column from dxc_k8s_cluster_status."""
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.drop_column("pvcs_details")
