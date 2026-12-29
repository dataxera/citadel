# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add internal sensitive_props_key column to dxc_nifi_platform.

Revision ID: d4e5f6a7b8c0
Revises: c3d4e5f6a7b9
Create Date: 2026-12-29 16:52:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c0"
down_revision: Union[str, None] = "c3d4e5f6a7b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable encrypted sensitive_props_key column to dxc_nifi_platform."""
    op.add_column(
        "dxc_nifi_platform",
        sa.Column(
            "sensitive_props_key",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove sensitive_props_key column from dxc_nifi_platform."""
    op.drop_column("dxc_nifi_platform", "sensitive_props_key")
