# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add license acceptance tracking columns to dxc_user

Revision ID: t5e7a9c13f46
Revises: s4d6f8b02e35
Create Date: 2026-12-06 14:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "t5e7a9c13f46"
down_revision: Union[str, Sequence[str], None] = "s4d6f8b02e35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add license_accepted, license_accepted_at, and license_accepted_edition to dxc_user."""
    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted_edition",
            sa.String(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove license acceptance tracking columns from dxc_user."""
    op.drop_column("dxc_user", "license_accepted_edition")
    op.drop_column("dxc_user", "license_accepted_at")
    op.drop_column("dxc_user", "license_accepted")
