# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add persisted encrypted password columns for NiFi admin and Trino/Doris keystores

Revision ID: b7e4f9a2c1d0
Revises: z9g5a6b7c8d9
Create Date: 2026-12-30 10:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b7e4f9a2c1d0"
down_revision: Union[str, None] = "z9g5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable secret columns for NiFi, Trino, and Doris."""
    op.add_column(
        "dxc_nifi_platform",
        sa.Column("admin_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_trino_platform",
        sa.Column("jks_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_doris_platform",
        sa.Column("jks_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_doris_platform",
        sa.Column("pkcs12_password", sa.String(), nullable=True),
    )


def downgrade() -> None:
    """Remove secret columns for NiFi, Trino, and Doris."""
    op.drop_column("dxc_doris_platform", "pkcs12_password")
    op.drop_column("dxc_doris_platform", "jks_password")
    op.drop_column("dxc_trino_platform", "jks_password")
    op.drop_column("dxc_nifi_platform", "admin_password")
