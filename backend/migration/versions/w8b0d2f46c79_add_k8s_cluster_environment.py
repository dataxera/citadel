# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add environment column to dxc_k8s_cluster

Revision ID: w8b0d2f46c79
Revises: v7a9c1e35b68
Create Date: 2026-12-06 15:42:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "w8b0d2f46c79"
down_revision: Union[str, Sequence[str], None] = "v7a9c1e35b68"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add environment column to dxc_k8s_cluster."""
    op.add_column(
        "dxc_k8s_cluster",
        sa.Column(
            "environment",
            sa.String(length=32),
            nullable=False,
            server_default="production",
        ),
    )


def downgrade() -> None:
    """Drop environment column from dxc_k8s_cluster."""
    op.drop_column("dxc_k8s_cluster", "environment")
