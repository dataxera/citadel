# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add deploy_state column to dxc_data_platform

Revision ID: q2b4d6f80c13
Revises: p1a3c5e79b02
Create Date: 2026-12-05 23:06:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "q2b4d6f80c13"
down_revision: Union[str, Sequence[str], None] = "p1a3c5e79b02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add deploy_state JSON column to dxc_data_platform."""
    op.add_column(
        "dxc_data_platform",
        sa.Column(
            "deploy_state",
            sqlalchemy_utils.types.json.JSONType(),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    """Drop deploy_state column from dxc_data_platform."""
    op.drop_column("dxc_data_platform", "deploy_state")
