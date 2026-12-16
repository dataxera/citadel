# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add pgsql backup encryption field

Revision ID: n6d0e1f2a3b4
Revises: m5c9d0e1f2a3
Create Date: 2026-12-16 17:41:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "n6d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "m5c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add backup_encryption column to dxc_pgsql_platform."""
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "backup_encryption",
            sa.String(),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    """Remove backup_encryption column from dxc_pgsql_platform."""
    op.drop_column("dxc_pgsql_platform", "backup_encryption")
