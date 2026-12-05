# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add enable_loadbalancer column to dxc_trino_platform

Revision ID: r3c5e7a91d24
Revises: q2b4d6f80c13
Create Date: 2026-12-06 03:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "r3c5e7a91d24"
down_revision: Union[str, Sequence[str], None] = "q2b4d6f80c13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add enable_loadbalancer boolean column to dxc_trino_platform."""
    op.add_column(
        "dxc_trino_platform",
        sa.Column(
            "enable_loadbalancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    """Drop enable_loadbalancer column from dxc_trino_platform."""
    op.drop_column("dxc_trino_platform", "enable_loadbalancer")
